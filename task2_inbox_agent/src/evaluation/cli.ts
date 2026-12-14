import { loadConfig } from "../config/index.js";
import { type EvaluationMode, runEvaluationSuite } from "./runner.js";

async function main(): Promise<void> {
  const isLive = process.argv.includes("--live");
  const config = loadConfig();
  const mode: EvaluationMode = isLive
    ? "LIVE_CLAUDE_AND_TASK1"
    : "OFFLINE_MOCKED";

  if (isLive && !config.anthropicApiKey) {
    console.error("Cannot run --live evaluation without ANTHROPIC_API_KEY set.");
    process.exit(1);
  }

  const report = await runEvaluationSuite({
    mode,
    ...(config.anthropicApiKey ? { anthropicApiKey: config.anthropicApiKey } : {}),
    claudeModel: config.claudeModel,
    kbApiBaseUrl: config.kbApiBaseUrl,
  });

  console.log(JSON.stringify(report, null, 2));
  if (report.failedCases > 0) {
    process.exit(1);
  }
}

main().catch((err) => {
  console.error("Evaluation failed:", err);
  process.exit(1);
});
