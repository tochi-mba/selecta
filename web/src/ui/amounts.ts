/** Sizes and money, said one way on every page. No React, so plain modules and workers can use
 * them too (ui/format.ts holds the rest of the number words and needs React). */

/** Decimal sizes: "640 KB", "8.4 MB", "107 MB", "1.2 GB". Whole megabytes from ten up. */
export function sizeWords(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return 'an unknown amount';
  if (bytes >= 1_000_000_000) return `${(bytes / 1_000_000_000).toFixed(1)} GB`;
  const mb = bytes / 1_000_000;
  if (mb >= 10) return `${Math.round(mb)} MB`;
  if (mb >= 1) return `${mb.toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1000))} KB`;
}

/** Money from minor units: 7900 GBP is "£79", 7950 is "£79.50", 7900 USD is "$79". An unknown
 * currency code reads "79.00 XYZ" rather than failing. */
export function money(minor: number, currency: string): string {
  const code = currency.toUpperCase();
  const whole = minor % 100 === 0;
  try {
    return new Intl.NumberFormat('en-GB', {
      style: 'currency', currency: code, currencyDisplay: 'narrowSymbol',
      minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: 2,
    }).format(minor / 100);
  } catch {
    return `${(minor / 100).toFixed(2)} ${code}`;
  }
}
