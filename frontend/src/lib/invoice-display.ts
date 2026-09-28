export const unverifiedInvoiceOwner = "Not available";

export function formatInvoiceAmount(
  value: string | number | null | undefined,
  currency: string | null | undefined,
): string {
  if (value == null || (typeof value === "string" && !value.trim())) {
    return "Not available";
  }
  const amount = Number(value);
  if (!Number.isFinite(amount)) {
    return "Not available";
  }

  const code = currency?.trim().toUpperCase();
  const decimal = new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amount);
  if (!code || !/^[A-Z]{3}$/.test(code)) {
    return `${decimal} (currency unavailable)`;
  }
  try {
    return new Intl.NumberFormat(code === "INR" ? "en-IN" : "en-US", {
      style: "currency",
      currency: code,
      currencyDisplay: "code",
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(amount);
  } catch {
    return `${decimal} (currency unavailable)`;
  }
}
