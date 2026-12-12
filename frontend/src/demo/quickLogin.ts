/**
 * One-click sign-in for live demos, so presenters can swap between roles quickly.
 *
 * Disabled unless VITE_DEMO_QUICK_LOGIN is set at dev-server start, as a JSON array:
 *   [{"label":"Admin","email":"admin@example.test","password":"..."}, ...]
 * Credentials are visible to anyone who loads the page, so only enable this for demo accounts.
 */
export type QuickLoginAccount = {
  label: string;
  email: string;
  password: string;
};

function parseQuickLoginAccounts(raw: unknown): QuickLoginAccount[] {
  if (typeof raw !== "string" || !raw.trim()) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is QuickLoginAccount =>
        typeof item === "object" &&
        item !== null &&
        typeof item.label === "string" &&
        typeof item.email === "string" &&
        typeof item.password === "string",
    );
  } catch {
    console.warn("VITE_DEMO_QUICK_LOGIN is not valid JSON; quick login is disabled.");
    return [];
  }
}

export const QUICK_LOGIN_ACCOUNTS: QuickLoginAccount[] = parseQuickLoginAccounts(
  import.meta.env.VITE_DEMO_QUICK_LOGIN,
);
