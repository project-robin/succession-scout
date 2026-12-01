"""Real public dataset download and Polars -> DuckDB ingestion (SBA PPP, TX Comptroller, DOL 5500 + 5500-SF)."""

from __future__ import annotations

import asyncio
import csv
import gc
import io
import logging
from datetime import date
from pathlib import Path
import zipfile

import duckdb
import httpx
import polars as pl

from backend.config import Settings, get_settings
from backend.pipeline.entity_resolution import enrich_dataframe_normalization

logger = logging.getLogger(__name__)

SBA_PPP_150K_URL = (
    "https://data.sba.gov/sites/default/files/distribution/SBA-OCA-2022-07-001/"
    "public_150k_plus_240930.csv"
)
TX_COMPTROLLER_CSV_URL = "https://data.texas.gov/resource/9cir-efmm.csv"


def _dol_zip_url(year: int, is_sf: bool) -> str:
    prefix = "F_5500_SF" if is_sf else "F_5500"
    return f"https://askebsa.dol.gov/FOIA%20Files/{year}/Latest/{prefix}_{year}_Latest.zip"


async def _download_ranged_async(url: str, tmp_path: Path, total_size: int, workers: int = 16) -> None:
    chunk_size = 1024 * 1024  # 1 MiB
    ranges = [(start, min(start + chunk_size - 1, total_size - 1)) for start in range(0, total_size, chunk_size)]
    with open(tmp_path, "wb") as f:
        f.truncate(total_size)

    sem = asyncio.Semaphore(workers)
    limits = httpx.Limits(max_connections=workers + 4, max_keepalive_connections=workers)
    async with httpx.AsyncClient(
        follow_redirects=True,
        http2=False,
        timeout=httpx.Timeout(connect=20.0, read=60.0, write=20.0, pool=20.0),
        limits=limits,
        headers={"User-Agent": "SuccessionScout/1.0"},
    ) as client:
        async def fetch_chunk(start: int, end: int) -> None:
            async with sem:
                for attempt in range(4):
                    try:
                        resp = await client.get(url, headers={"Range": f"bytes={start}-{end}"})
                        if resp.status_code not in (200, 206):
                            resp.raise_for_status()
                        data = resp.content
                        with open(tmp_path, "r+b") as f:
                            f.seek(start)
                            f.write(data)
                        return
                    except Exception:
                        if attempt == 3:
                            raise
                        await asyncio.sleep(0.5 * (attempt + 1))

        await asyncio.gather(*(fetch_chunk(s, e) for s, e in ranges))


def download_file(url: str, dest: Path, *, skip_existing: bool = True) -> Path:
    """Download a remote file atomically, using HTTP/1.1 parallel Range requests when supported."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if skip_existing and dest.exists() and dest.stat().st_size > 10_000:
        logger.info("Using cached file %s (%.1f MB)", dest, dest.stat().st_size / 1e6)
        return dest

    tmp_path = dest.with_suffix(dest.suffix + ".tmp")
    logger.info("Downloading %s -> %s", url, dest)
    with httpx.Client(follow_redirects=True, http2=False, timeout=30.0) as client:
        head = client.head(url, headers={"User-Agent": "SuccessionScout/1.0"})
        total_size = int(head.headers.get("content-length") or 0)
        accept_ranges = (head.headers.get("accept-ranges") or "").lower() == "bytes"
        final_url = str(head.url)

    if accept_ranges and total_size >= 2_000_000:
        logger.info("Parallel Range download (%.1f MB) from %s", total_size / 1e6, final_url)
        try:
            asyncio.get_running_loop()
            # Already inside an event loop: run ranged download in a dedicated worker thread
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                ex.submit(asyncio.run, _download_ranged_async(final_url, tmp_path, total_size)).result()
        except RuntimeError:
            asyncio.run(_download_ranged_async(final_url, tmp_path, total_size))
    else:
        with httpx.Client(follow_redirects=True, http2=False, timeout=240.0) as client:
            with client.stream("GET", url, headers={"User-Agent": "SuccessionScout/1.0"}) as resp:
                resp.raise_for_status()
                with open(tmp_path, "wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                        f.write(chunk)
    tmp_path.replace(dest)
    logger.info("Downloaded %s (%.1f MB)", dest, dest.stat().st_size / 1e6)
    return dest


def ingest_sba_ppp(
    conn: duckdb.DuckDBPyConnection,
    *,
    state: str = "TX",
    naics: str = "238220",
    min_loan: float = 150_000.0,
    raw_dir: Path | None = None,
    skip_download: bool = False,
) -> tuple[pl.DataFrame, int]:
    """Download and filter SBA PPP 150k+ FOIA dataset for target state + NAICS."""
    cfg = get_settings()
    rdir = raw_dir or cfg.raw_data_dir
    csv_path = download_file(SBA_PPP_150K_URL, rdir / "ppp_150k_plus.csv", skip_existing=True or skip_download)

    lazy = pl.scan_csv(
        csv_path,
        encoding="utf8-lossy",
        infer_schema_length=2000,
        ignore_errors=True,
        schema_overrides={
            "LoanNumber": pl.Utf8,
            "BorrowerZip": pl.Utf8,
            "NAICSCode": pl.Utf8,
            "BorrowerState": pl.Utf8,
            "DateApproved": pl.Utf8,
            "ForgivenessDate": pl.Utf8,
        },
    )

    filtered = (
        lazy.select(
            [
                pl.col("LoanNumber").cast(pl.Utf8).str.strip_chars().alias("loan_number"),
                pl.col("BorrowerName").cast(pl.Utf8).str.strip_chars().alias("borrower_name"),
                pl.col("BorrowerAddress").cast(pl.Utf8).str.strip_chars().alias("borrower_address"),
                pl.col("BorrowerCity").cast(pl.Utf8).str.strip_chars().alias("borrower_city"),
                pl.col("BorrowerState").cast(pl.Utf8).str.strip_chars().str.to_uppercase().alias("borrower_state"),
                pl.col("BorrowerZip").cast(pl.Utf8).str.strip_chars().alias("borrower_zip"),
                pl.col("NAICSCode").cast(pl.Utf8).str.strip_chars().alias("naics_code"),
                pl.col("BusinessType").cast(pl.Utf8).str.strip_chars().alias("business_type"),
                pl.col("JobsReported").cast(pl.Float64, strict=False).alias("jobs_reported"),
                pl.col("CurrentApprovalAmount").cast(pl.Float64, strict=False).alias("current_approval_amount"),
                pl.col("ForgivenessAmount").cast(pl.Float64, strict=False).alias("forgiveness_amount"),
                pl.col("ForgivenessDate").cast(pl.Utf8).str.strip_chars().alias("forgiveness_date"),
                pl.col("DateApproved").cast(pl.Utf8).str.strip_chars().alias("date_approved"),
                pl.col("LoanStatus").cast(pl.Utf8).str.strip_chars().alias("loan_status"),
            ]
        )
        .filter(
            (pl.col("borrower_state") == state.upper())
            & (pl.col("naics_code") == str(naics))
            & (pl.col("current_approval_amount") >= float(min_loan))
        )
        .collect()
    )

    enriched = enrich_dataframe_normalization(
        filtered,
        name_col="borrower_name",
        addr_col="borrower_address",
        city_col="borrower_city",
        zip_col="borrower_zip",
    )

    conn.execute("DELETE FROM raw_ppp_loans")
    conn.register("_tmp_ppp", enriched)
    conn.execute("INSERT INTO raw_ppp_loans SELECT * FROM _tmp_ppp")
    conn.unregister("_tmp_ppp")
    logger.info("Ingested %d raw PPP rows for %s / NAICS %s", enriched.height, state, naics)
    return enriched, enriched.height


def ingest_tx_comptroller(
    conn: duckdb.DuckDBPyConnection,
    *,
    min_age_years: int = 30,
    raw_dir: Path | None = None,
    skip_download: bool = False,
) -> tuple[pl.DataFrame, int]:
    """Fetch aged Texas Active Franchise Taxpayers from data.texas.gov Socrata CSV API."""
    cfg = get_settings()
    rdir = raw_dir or cfg.raw_data_dir
    rdir.mkdir(parents=True, exist_ok=True)
    cached_csv = rdir / f"tx_comptroller_aged_{min_age_years}yr.csv"

    today = date.today()
    cutoff_year = today.year - min_age_years
    cutoff_iso = f"{cutoff_year}-12-31T23:59:59.000"

    if not (cached_csv.exists() and cached_csv.stat().st_size > 100_000):
        logger.info("Streaming TX Comptroller records with start date <= %s", cutoff_iso)
        where_clause = (
            f"sos_charter_date <= '{cutoff_iso}' OR responsibility_beginning_date <= '{cutoff_iso}'"
        )
        tmp_csv = cached_csv.with_suffix(".csv.tmp")
        limit = 50_000
        offset = 0
        wrote_header = False
        with httpx.Client(follow_redirects=True, timeout=120.0) as client, open(tmp_csv, "wb") as out_f:
            while True:
                resp = client.get(
                    TX_COMPTROLLER_CSV_URL,
                    params={
                        "$where": where_clause,
                        "$order": "taxpayer_number",
                        "$limit": str(limit),
                        "$offset": str(offset),
                    },
                    headers={"User-Agent": "SuccessionScout/1.0"},
                )
                resp.raise_for_status()
                lines = resp.content.splitlines(keepends=True)
                if len(lines) <= 1:
                    break
                if not wrote_header:
                    out_f.write(lines[0])
                    wrote_header = True
                out_f.writelines(lines[1:])
                row_count = len(lines) - 1
                logger.info("Fetched TX Comptroller page offset=%d rows=%d", offset, row_count)
                if row_count < limit:
                    break
                offset += limit
        tmp_csv.replace(cached_csv)
    else:
        logger.info("Using cached TX Comptroller CSV: %s", cached_csv)

    raw_df = pl.read_csv(
        cached_csv,
        encoding="utf8-lossy",
        infer_schema_length=1000,
        ignore_errors=True,
        schema_overrides={
            "taxpayer_number": pl.Utf8,
            "taxpayer_name": pl.Utf8,
            "taxpayer_address": pl.Utf8,
            "taxpayer_city": pl.Utf8,
            "taxpayer_state": pl.Utf8,
            "taxpayer_zip": pl.Utf8,
            "taxpayer_organizational_type": pl.Utf8,
            "secretary_of_state_sos_or_coa_file_number": pl.Utf8,
            "sos_charter_date": pl.Utf8,
            "responsibility_beginning_date": pl.Utf8,
            "sos_status_code": pl.Utf8,
            "right_to_transact_business_code": pl.Utf8,
        },
    )

    cleaned = (
        raw_df.select(
            [
                pl.col("taxpayer_number").cast(pl.Utf8).str.strip_chars().alias("taxpayer_number"),
                pl.col("taxpayer_name").cast(pl.Utf8).str.strip_chars().alias("taxpayer_name"),
                pl.col("taxpayer_address").cast(pl.Utf8).str.strip_chars().alias("taxpayer_address"),
                pl.col("taxpayer_city").cast(pl.Utf8).str.strip_chars().alias("taxpayer_city"),
                pl.col("taxpayer_state").cast(pl.Utf8).str.strip_chars().str.to_uppercase().alias("taxpayer_state"),
                pl.col("taxpayer_zip").cast(pl.Utf8).str.strip_chars().alias("taxpayer_zip"),
                pl.col("taxpayer_organizational_type").cast(pl.Utf8).str.strip_chars().alias("organizational_type"),
                pl.col("secretary_of_state_sos_or_coa_file_number")
                .cast(pl.Utf8)
                .str.strip_chars()
                .alias("sos_file_number"),
                pl.col("sos_charter_date").cast(pl.Utf8).str.strip_chars().alias("sos_charter_date"),
                pl.col("responsibility_beginning_date")
                .cast(pl.Utf8)
                .str.strip_chars()
                .alias("responsibility_beginning_date"),
                pl.col("sos_status_code").cast(pl.Utf8).str.strip_chars().str.to_uppercase().alias("sos_status_code"),
                pl.col("right_to_transact_business_code")
                .cast(pl.Utf8)
                .str.strip_chars()
                .str.to_uppercase()
                .alias("right_to_transact_business_code"),
            ]
        )
        .with_columns(
            pl.coalesce(
                [
                    pl.col("sos_charter_date").str.slice(0, 10).str.to_date("%Y-%m-%d", strict=False),
                    pl.col("responsibility_beginning_date").str.slice(0, 10).str.to_date("%Y-%m-%d", strict=False),
                ]
            ).alias("effective_start_date")
        )
        .with_columns(
            ((pl.lit(today) - pl.col("effective_start_date")).dt.total_days() / 365.25).alias("company_age_years")
        )
        .filter(
            pl.col("effective_start_date").is_not_null()
            & (pl.col("company_age_years") >= float(min_age_years))
            & (
                (pl.col("right_to_transact_business_code") == "A")
                | (pl.col("sos_status_code") == "A")
            )
        )
    )

    enriched = enrich_dataframe_normalization(
        cleaned,
        name_col="taxpayer_name",
        addr_col="taxpayer_address",
        city_col="taxpayer_city",
        zip_col="taxpayer_zip",
    )

    # Reorder columns to match raw_tx_comptroller schema exactly
    ordered = enriched.select(
        [
            "taxpayer_number",
            "taxpayer_name",
            "taxpayer_address",
            "taxpayer_city",
            "taxpayer_state",
            "taxpayer_zip",
            "organizational_type",
            "sos_file_number",
            "sos_charter_date",
            "responsibility_beginning_date",
            "effective_start_date",
            "company_age_years",
            "sos_status_code",
            "right_to_transact_business_code",
            "norm_name",
            "norm_dba",
            "norm_core_name",
            "norm_address",
            "street_number",
            "zip5",
            "norm_city",
        ]
    )

    conn.execute("DELETE FROM raw_tx_comptroller")
    conn.register("_tmp_tx", ordered)
    conn.execute("INSERT INTO raw_tx_comptroller SELECT * FROM _tmp_tx")
    conn.unregister("_tmp_tx")
    logger.info("Ingested %d aged active TX Comptroller entities (>= %d yrs)", ordered.height, min_age_years)
    return ordered, ordered.height


def _pick_col(header_map: dict[str, str], candidates: list[str]) -> str | None:
    for cand in candidates:
        found = header_map.get(cand.upper())
        if found:
            return found
    return None


def _extract_dol_csv_from_zip(zip_path: Path, dest_csv: Path) -> Path:
    if dest_csv.exists() and dest_csv.stat().st_size > 100_000:
        return dest_csv
    with zipfile.ZipFile(zip_path, "r") as zf:
        csv_infos = [i for i in zf.infolist() if i.filename.lower().endswith(".csv")]
        if not csv_infos:
            raise RuntimeError(f"No CSV file found inside DOL archive: {zip_path}")
        target = max(csv_infos, key=lambda i: i.file_size)
        tmp_csv = dest_csv.with_suffix(".csv.tmp")
        with zf.open(target) as src, open(tmp_csv, "wb") as dst:
            while True:
                buf = src.read(4 * 1024 * 1024)
                if not buf:
                    break
                dst.write(buf)
        tmp_csv.replace(dest_csv)
    return dest_csv


def _load_single_dol_csv(csv_path: Path, *, source_form: str, default_year: int, state: str) -> pl.DataFrame:
    with open(csv_path, "r", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(io.StringIO(f.readline()))
        headers = next(reader)
    header_map = {h.strip().upper(): h for h in headers}

    col_ack = _pick_col(header_map, ["ACK_ID"])
    col_ein = _pick_col(header_map, ["SPONS_DFE_EIN", "SF_SPONS_EIN"])
    col_pn = _pick_col(header_map, ["SPONS_DFE_PN", "SF_PLAN_NUM"])
    col_spons_name = _pick_col(header_map, ["SPONSOR_DFE_NAME", "SF_SPONSOR_NAME", "SF_SPONS_NAME"])
    col_dba = _pick_col(header_map, ["SPONS_DFE_DBA_NAME", "SF_SPONSOR_DFE_DBA_NAME", "SF_SPONS_DBA_NAME"])
    col_plan_name = _pick_col(header_map, ["PLAN_NAME", "SF_PLAN_NAME"])
    col_mail_addr = _pick_col(
        header_map,
        ["SPONS_DFE_MAIL_US_ADDRESS1", "SF_SPONS_US_ADDRESS1", "SF_US_ADDRESS1", "SF_SPONS_MAIL_ADDRESS1"],
    )
    col_mail_city = _pick_col(
        header_map,
        ["SPONS_DFE_MAIL_US_CITY", "SF_SPONS_US_CITY", "SF_US_CITY", "SF_SPONS_MAIL_CITY"],
    )
    col_mail_state = _pick_col(
        header_map,
        ["SPONS_DFE_MAIL_US_STATE", "SF_SPONS_US_STATE", "SF_US_STATE", "SF_SPONS_MAIL_STATE"],
    )
    col_mail_zip = _pick_col(
        header_map,
        ["SPONS_DFE_MAIL_US_ZIP", "SF_SPONS_US_ZIP", "SF_US_ZIP", "SF_SPONS_MAIL_ZIP"],
    )
    col_loc_addr = _pick_col(
        header_map,
        ["SPONS_DFE_LOC_US_ADDRESS1", "SF_SPONS_LOC_US_ADDRESS1", "SF_LOC_US_ADDRESS1", "SF_SPONS_LOC_ADDRESS1"],
    )
    col_loc_city = _pick_col(
        header_map,
        ["SPONS_DFE_LOC_US_CITY", "SF_SPONS_LOC_US_CITY", "SF_LOC_US_CITY", "SF_SPONS_LOC_CITY"],
    )
    col_loc_state = _pick_col(
        header_map,
        ["SPONS_DFE_LOC_US_STATE", "SF_SPONS_LOC_US_STATE", "SF_LOC_US_STATE", "SF_SPONS_LOC_STATE"],
    )
    col_loc_zip = _pick_col(
        header_map,
        ["SPONS_DFE_LOC_US_ZIP", "SF_SPONS_LOC_US_ZIP", "SF_LOC_US_ZIP", "SF_SPONS_LOC_ZIP"],
    )
    col_active = _pick_col(
        header_map,
        [
            "TOT_ACTIVE_PARTCP_CNT",
            "SF_TOT_ACT_PARTCP_EOY_CNT",
            "SF_TOT_ACTIVE_PARTCP_CNT",
            "SF_TOT_PARTCP_EOY_CNT",
            "TOT_ACT_RTD_SEP_BENEF_CNT",
        ],
    )
    col_total = _pick_col(
        header_map,
        ["TOT_PARTCP_BOY_CNT", "SF_TOT_PARTCP_BOY_CNT", "TOT_ACT_RTD_SEP_BENEF_CNT", "SF_TOT_PARTCP_EOY_CNT"],
    )
    col_pension = _pick_col(header_map, ["TYPE_PENSION_BNFT_CODE", "SF_TYPE_PENSION_BNFT_CODE"])
    col_welfare = _pick_col(header_map, ["TYPE_WELFARE_BNFT_CODE", "SF_TYPE_WELFARE_BNFT_CODE"])
    col_final = _pick_col(header_map, ["FINAL_FILING_IND", "SF_FINAL_FILING_IND"])
    col_year_begin = _pick_col(header_map, ["FORM_PLAN_YEAR_BEGIN_DATE", "SF_PLAN_YEAR_BEGIN_DATE"])

    logger.info(
        "DOL %s (%s) mapped cols: sponsor=%s, mail_state=%s, loc_state=%s, active=%s, total=%s",
        source_form,
        csv_path.name,
        col_spons_name,
        col_mail_state,
        col_loc_state,
        col_active,
        col_total,
    )
    if col_spons_name is None or (col_mail_state is None and col_loc_state is None):
        raise RuntimeError(
            f"Missing required DOL columns in {csv_path.name} ({source_form}). "
            f"Sample headers: {headers[:30]}"
        )

    needed_cols = [
        c
        for c in {
            col_ack,
            col_ein,
            col_pn,
            col_spons_name,
            col_dba,
            col_plan_name,
            col_mail_addr,
            col_mail_city,
            col_mail_state,
            col_mail_zip,
            col_loc_addr,
            col_loc_city,
            col_loc_state,
            col_loc_zip,
            col_active,
            col_total,
            col_pension,
            col_welfare,
            col_final,
            col_year_begin,
        }
        if c is not None
    ]
    overrides = {c: pl.Utf8 for c in needed_cols}

    def _str_expr(col_name: str | None, alias: str) -> pl.Expr:
        if col_name is None:
            return pl.lit(None, dtype=pl.Utf8).alias(alias)
        return pl.col(col_name).cast(pl.Utf8).str.strip_chars().alias(alias)

    def _int_expr(col_name: str | None, alias: str) -> pl.Expr:
        if col_name is None:
            return pl.lit(0, dtype=pl.Int64).alias(alias)
        return pl.coalesce([pl.col(col_name).cast(pl.Float64, strict=False).cast(pl.Int64), pl.lit(0)]).alias(alias)

    lazy = pl.scan_csv(
        csv_path,
        encoding="utf8-lossy",
        low_memory=True,
        infer_schema_length=500,
        ignore_errors=True,
        schema_overrides=overrides,
    )

    state_u = state.upper()
    query = (
        lazy.select(
            [
                _str_expr(col_ack, "ack_id"),
                _str_expr(col_ein, "ein"),
                _str_expr(col_pn, "plan_number"),
                _str_expr(col_spons_name, "sponsor_name"),
                _str_expr(col_dba, "sponsor_dba_name"),
                _str_expr(col_plan_name, "plan_name"),
                _str_expr(col_mail_addr, "mail_address"),
                _str_expr(col_mail_city, "mail_city"),
                _str_expr(col_mail_state, "mail_state").str.to_uppercase().alias("mail_state"),
                _str_expr(col_mail_zip, "mail_zip"),
                _str_expr(col_loc_addr, "loc_address"),
                _str_expr(col_loc_city, "loc_city"),
                _str_expr(col_loc_state, "loc_state").str.to_uppercase().alias("loc_state"),
                _str_expr(col_loc_zip, "loc_zip"),
                _int_expr(col_active, "active_participants"),
                _int_expr(col_total, "total_participants"),
                _str_expr(col_pension, "type_pension_code"),
                _str_expr(col_welfare, "type_welfare_code"),
                _str_expr(col_final, "_final_raw"),
                _str_expr(col_year_begin, "_year_begin_raw"),
            ]
        )
        .filter((pl.col("mail_state") == state_u) | (pl.col("loc_state") == state_u))
    )
    try:
        df = query.collect(engine="streaming")
    except TypeError:
        df = query.collect()

    if df.is_empty():
        return df

    df = df.with_columns(
        pl.coalesce(
            [
                pl.col("_year_begin_raw").str.slice(0, 4).cast(pl.Int64, strict=False),
                pl.lit(default_year, dtype=pl.Int64),
            ]
        ).alias("plan_year"),
        pl.lit(source_form, dtype=pl.Utf8).alias("source_form"),
        (pl.coalesce([pl.col("_final_raw"), pl.lit("")]) == "1").alias("is_final_filing"),
        (
            (pl.coalesce([pl.col("type_welfare_code"), pl.lit("")]) != "")
            & (pl.coalesce([pl.col("type_pension_code"), pl.lit("")]) == "")
        ).alias("is_welfare_only"),
        pl.coalesce([pl.col("loc_address"), pl.col("mail_address")]).alias("_eff_addr"),
        pl.coalesce([pl.col("loc_city"), pl.col("mail_city")]).alias("_eff_city"),
        pl.coalesce([pl.col("loc_zip"), pl.col("mail_zip")]).alias("_eff_zip"),
    ).drop(["_final_raw", "_year_begin_raw"])

    enriched = enrich_dataframe_normalization(
        df,
        name_col="sponsor_name",
        addr_col="_eff_addr",
        city_col="_eff_city",
        zip_col="_eff_zip",
        dba_col="sponsor_dba_name",
    ).drop(["_eff_addr", "_eff_city", "_eff_zip"])

    return enriched.select(
        [
            "ack_id",
            "ein",
            "plan_number",
            "plan_year",
            "source_form",
            "sponsor_name",
            "sponsor_dba_name",
            "plan_name",
            "mail_address",
            "mail_city",
            "mail_state",
            "mail_zip",
            "loc_address",
            "loc_city",
            "loc_state",
            "loc_zip",
            "active_participants",
            "total_participants",
            "type_pension_code",
            "type_welfare_code",
            "is_final_filing",
            "is_welfare_only",
            "norm_name",
            "norm_dba",
            "norm_core_name",
            "norm_address",
            "street_number",
            "zip5",
            "norm_city",
        ]
    )


def ingest_dol_5500(
    conn: duckdb.DuckDBPyConnection,
    *,
    state: str = "TX",
    years: tuple[int, ...] = (2024, 2025),
    raw_dir: Path | None = None,
    skip_download: bool = False,
) -> int:
    """Download and stream BOTH DOL Form 5500 (full) and Form 5500-SF into DuckDB one file at a time."""
    cfg = get_settings()
    rdir = raw_dir or cfg.raw_data_dir
    conn.execute("DELETE FROM raw_dol_5500")
    total_rows = 0

    for yr in years:
        for is_sf, source_form in ((False, "dol_5500_full"), (True, "dol_5500_sf")):
            zip_name = f"{'f_5500_sf' if is_sf else 'f_5500'}_{yr}_latest.zip"
            zip_path = download_file(
                _dol_zip_url(yr, is_sf),
                rdir / zip_name,
                skip_existing=True or skip_download,
            )
            extracted_csv = _extract_dol_csv_from_zip(zip_path, rdir / f"{source_form}_{yr}.csv")
            part = _load_single_dol_csv(
                extracted_csv,
                source_form=source_form,
                default_year=yr,
                state=state,
            )
            logger.info("Loaded %d %s rows for %s (%d)", part.height, source_form, state, yr)
            if not part.is_empty():
                conn.register("_tmp_dol", part)
                conn.execute("INSERT INTO raw_dol_5500 SELECT * FROM _tmp_dol")
                conn.unregister("_tmp_dol")
                total_rows += part.height
            del part
            gc.collect()

    return total_rows
