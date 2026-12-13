const MAX_UNBIASED_UINT32 = 4294967290;

function toHex(buffer: ArrayBuffer): string {
  return Array.from(new Uint8Array(buffer))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

async function sha256Hex(input: string): Promise<string> {
  const bytes = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return toHex(digest);
}

async function hmacSha256Hex(keyStr: string, msgStr: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(keyStr),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(msgStr));
  return toHex(sig);
}

export interface ClientVerificationResult {
  seedHashMatches: boolean;
  outcomeMatches: boolean;
  computedSeedHash: string;
  computedHmac: string;
  computedOutcome: number;
}

export async function verifyRoundInBrowser(params: {
  serverSeed: string;
  expectedSeedHash: string;
  clientSeed: string;
  nonce: number;
  claimedCsprngOutcome: number;
}): Promise<ClientVerificationResult> {
  const computedSeedHash = await sha256Hex(params.serverSeed);
  const computedHmac = await hmacSha256Hex(
    params.serverSeed,
    `${params.clientSeed}:${params.nonce}`
  );

  let current = computedHmac;
  let computedOutcome = 0;
  let found = false;

  while (!found) {
    for (let offset = 0; offset < 64; offset += 8) {
      const val = parseInt(current.slice(offset, offset + 8), 16);
      if (val < MAX_UNBIASED_UINT32) {
        computedOutcome = val % 10;
        found = true;
        break;
      }
    }
    if (!found) {
      current = await sha256Hex(current);
    }
  }

  return {
    seedHashMatches: computedSeedHash === params.expectedSeedHash,
    outcomeMatches: computedOutcome === params.claimedCsprngOutcome,
    computedSeedHash,
    computedHmac,
    computedOutcome,
  };
}
