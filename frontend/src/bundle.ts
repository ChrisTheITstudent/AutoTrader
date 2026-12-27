// Verify reviewed local bytes before parsing. Windows checkouts may use CRLF.
export async function check(bytes: string, pin: string) {
  const input = new TextEncoder().encode(bytes.replaceAll('\r\n', '\n'));
  const digest = await crypto.subtle.digest('SHA-256', input);
  if (Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, '0')).join('') !== pin)
    throw Error('Unexpected evidence');
}

export function freeze(value: unknown): void {
  if (!value || typeof value !== 'object') return;
  Object.values(value).forEach(freeze);
  Object.freeze(value);
}
