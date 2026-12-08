/** Display helpers (plan §0: INR default with Indian digit grouping, USD supported). */

export function formatMinor(
  amount: number | null | undefined,
  currency: "INR" | "USD",
): string {
  if (amount === null || amount === undefined) return "—";
  const symbol = currency === "INR" ? "₹" : "$";
  const locale = currency === "INR" ? "en-IN" : "en-US"; // en-IN: 1,50,000.00
  const value = (amount / 100).toLocaleString(locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return `${symbol}${value}`;
}

/**
 * Parse a user-typed amount ("1500", "1500.5", "1500.50") into integer
 * minor units — string math, never floats (0.29 * 100 !== 29 in binary).
 * Returns null for anything that isn't a plain non-negative amount.
 */
export function parseAmountToMinor(input: string): number | null {
  const s = input.trim();
  if (!/^\d+(?:\.\d{1,2})?$/.test(s)) return null;
  const [whole, frac = ""] = s.split(".");
  return Number(whole) * 100 + (frac ? Number((frac + "00").slice(0, 2)) : 0);
}

/** Minor units back to a plain input value (display only; two decimals). */
export function minorToAmountInput(minor: number): string {
  return (minor / 100).toFixed(2);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}
