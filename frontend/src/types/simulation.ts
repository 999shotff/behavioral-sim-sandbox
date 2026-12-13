export type RoundPhase = "OPEN" | "LOCKED" | "SETTLED";
export type RngMode = "CSPRNG" | "LIQUIDITY_SIM";

export interface RoundState {
  round_id: string;
  round_number: number;
  phase: RoundPhase;
  rng_mode: RngMode;
  rake_rate: string;
  elapsed_sec: number;
  seconds_remaining: number;
  server_seed_hash: string;
  server_seed: string | null;
  client_seed: string;
  nonce: number;
  hmac_digest: string | null;
  winning_number: number | null;
  winning_colors: string[] | null;
  winning_size: "BIG" | "SMALL" | null;
  csprng_counterfactual_number: number | null;
  total_pool_amount: string;
  total_payout_amount: string;
  total_rake_amount: string;
  csprng_counterfactual_payout: string;
  counterfactual_payout_delta: string;
  actual_house_edge_bps: string;
  exposure_map: Record<string, string>;
}

export interface RoundHistoryItem {
  round_number: number;
  rng_mode: RngMode;
  winning_number: number;
  winning_colors: string[];
  winning_size: "BIG" | "SMALL";
  csprng_counterfactual_number: number;
  server_seed_hash: string;
  server_seed: string;
  client_seed: string;
  nonce: number;
  hmac_digest: string;
  total_pool_amount: string;
  total_payout_amount: string;
  counterfactual_payout_delta: string;
  actual_house_edge_bps: string;
  settled_at: string | null;
}

export interface AgentTelemetryRow {
  agent_id: string;
  handle: string;
  archetype: string;
  selection: string | null;
  virtual_amount: string | null;
  balance: string;
  rationale: string | null;
  cognitive_bias: string;
  tilt_intensity: number;
  tilt_label: string;
  bankroll_ruin_risk: number;
  route: "auto" | "review";
  answer_confidence: Record<string, number | null>;
  prediction_set: Record<string, unknown>;
}

export interface SwarmTelemetryBatch {
  round_number: number;
  evaluated_agents: number;
  latency_ms?: number;
  used_fallback?: boolean;
  bias_counts: Record<string, number>;
  bias_percentages: Record<string, number>;
  tilt_counts: Record<string, number>;
  avg_bankroll_ruin_risk?: number;
  conformal_routes?: { auto: number; review: number };
  agents: AgentTelemetryRow[];
}

export interface ArchetypeBankrollPoint {
  round: number;
  LOSS_AVERSE_CONSERVATIVE: number;
  MARTINGALE_CHASER: number;
  FOMO_HERD_FOLLOWER: number;
  ANALYTICAL_CONTRARIAN: number;
}
