// Runs `unit` or `built` elections portal tests via web-shared.
import { runPortalTests } from "web-shared/scripts/run-tests";

runPortalTests({ scriptUrl: import.meta.url, testTimeoutMs: 300_000 });
