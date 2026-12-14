import { buildInboxAgentServer } from "./api/index.js";
import { loadConfig } from "./config/index.js";

async function main(): Promise<void> {
  const config = loadConfig();
  const server = buildInboxAgentServer({ config });

  const shutdown = async () => {
    await server.close();
    process.exit(0);
  };
  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);

  await server.app.listen({
    host: config.host,
    port: config.port,
  });

  console.log(
    `Task 2 Inbox Agent listening at http://${config.host}:${config.port} (Task 1 KB: ${config.kbApiBaseUrl}, Kill Switch: ${config.globalKillSwitch})`,
  );
}

main().catch((err) => {
  console.error("Failed to start Inbox Agent server:", err);
  process.exit(1);
});
