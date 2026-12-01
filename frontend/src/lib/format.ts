export function formatMoneyCompact(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  if (val >= 1_000_000) return `$${(val / 1_000_000).toFixed(2)}M`;
  if (val >= 1_000) return `$${Math.round(val / 1_000)}K`;
  return `$${Math.round(val)}`;
}

export function formatMoneyFull(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(val);
}

export function formatPct(prob: number | null | undefined, isAlreadyPct = false): string {
  if (prob === null || prob === undefined || Number.isNaN(prob)) return "—";
  const pct = isAlreadyPct ? prob : prob * 100;
  return `${pct.toFixed(0)}%`;
}

export function formatTierLabel(tier: string | null | undefined): string {
  switch (tier) {
    case "prime_succession":
      return "Prime Succession";
    case "distressed_turnaround":
      return "Distressed Turnaround";
    case "already_transitioned":
      return "Already Transitioned";
    case "insufficient_signal":
      return "Insufficient Signal";
    default:
      return "Unscored";
  }
}

export function formatHeadcountSource(src: string | null | undefined): string {
  switch (src) {
    case "dol_5500_full":
      return "DOL 5500";
    case "dol_5500_sf":
      return "DOL 5500-SF";
    case "ppp_2020_fallback":
      return "PPP Fallback";
    default:
      return "Unknown";
  }
}

export function formatMatchMethod(method: string | null | undefined): string {
  switch (method) {
    case "exact_name_state":
      return "Exact Name+State";
    case "fuzzy_zip_address":
      return "Fuzzy ZIP+Addr";
    case "drex_arbiter":
      return "Drex Arbiter";
    default:
      return method || "—";
  }
}
