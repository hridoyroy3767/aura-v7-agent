import process from "node:process";
import type { IncomingMessage } from "node:http";
import type { Duplex } from "node:stream";
import type { TLSSocket } from "node:tls";
import type { Plugin } from "vite";
import { WebSocket, WebSocketServer } from "ws";
import { bindLiveConnection, GEMINI_LIVE_ENDPOINT, getLiveConfig, validateLiveUpgrade, type LiveSocket } from "./src/lib/live-relay.server";

function liveSocket(socket: WebSocket): LiveSocket {
  return {
    get readyState() { return socket.readyState; },
    send(data) { if (socket.readyState === WebSocket.OPEN) socket.send(data); },
    close(code = 1000, reason) { if (socket.readyState < WebSocket.CLOSING) socket.close(code, reason); },
    onOpen(handler) { socket.once("open", handler); },
    onMessage(handler) { socket.on("message", (data, binary) => handler(binary ? data : data.toString())); },
    onClose(handler) { socket.once("close", handler); },
    onError(handler) { socket.once("error", handler); },
  };
}

function upgradeRequest(request: IncomingMessage): Request {
  const headers = new Headers();
  for (const [name, value] of Object.entries(request.headers)) {
    for (const item of Array.isArray(value) ? value : value === undefined ? [] : [value]) headers.append(name, item);
  }
  const hostValue = request.headers["x-forwarded-host"] ?? request.headers.host;
  const host = (Array.isArray(hostValue) ? hostValue[0] : hostValue)?.split(",", 1)[0]?.trim();
  if (!host) throw new Error("Missing voice request host");
  const protoValue = request.headers["x-forwarded-proto"];
  const forwardedProto = (Array.isArray(protoValue) ? protoValue[0] : protoValue)?.split(",", 1)[0]?.trim();
  const protocol = forwardedProto === "https" ? "https:" : forwardedProto === "http" || !forwardedProto
    ? ((request.socket as TLSSocket).encrypted ? "https:" : "http:")
    : (() => { throw new Error("Invalid forwarded protocol"); })();
  const origin = new URL(`${protocol}//${host}`).origin;
  const url = new URL(request.url ?? "/", origin);
  if (url.origin !== origin) throw new Error("Invalid voice request URL");
  return new Request(url, { method: request.method ?? "GET", headers });
}

function rejectUpgrade(socket: Duplex, status: number) {
  if (!socket.destroyed) socket.end(`HTTP/1.1 ${status} Voice connection rejected\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`);
}

export function liveVoiceDev(): Plugin {
  let dispose = () => {};
  return {
    name: "gemini-live-voice-dev",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use("/api/live/status", (request, response) => {
        response.setHeader("cache-control", "no-store");
        response.setHeader("content-type", "application/json; charset=utf-8");
        if (request.method !== "GET") {
          response.statusCode = 405;
          response.end(JSON.stringify({ configured: false }));
          return;
        }
        response.statusCode = 200;
        response.end(JSON.stringify({ configured: Boolean(process.env["GEMINI_API_KEY"]) }));
      });
      const httpServer = server.httpServer;
      if (!httpServer) throw new Error("Live voice preview requires Vite's HTTP server");
      const sockets = new WebSocketServer({ noServer: true, maxPayload: 1024 * 1024 });
      const MAX_LIVE_SESSIONS = 1;
      let disposed = false;
      const upgrade = (request: IncomingMessage, socket: Duplex, head: Buffer) => {
        if (request.url?.split("?", 1)[0] !== "/api/live") return;
        socket.on("error", () => {});
        const timer = setTimeout(() => socket.destroy(), 10_000);
        timer.unref();
        try {
          const rejection = validateLiveUpgrade(upgradeRequest(request));
          if (rejection) return rejectUpgrade(socket, rejection.status);
          if (sockets.clients.size >= MAX_LIVE_SESSIONS) return rejectUpgrade(socket, 429);
          const config = getLiveConfig();
          sockets.handleUpgrade(request, socket, head, (browser) => {
            const upstreamUrl = new URL(GEMINI_LIVE_ENDPOINT);
            upstreamUrl.searchParams.set("key", config.apiKey);
            const upstream = new WebSocket(upstreamUrl, { maxPayload: 2 * 1024 * 1024 });
            bindLiveConnection(liveSocket(browser), config, liveSocket(upstream));
          });
        } catch {
          rejectUpgrade(socket, 503);
        } finally {
          clearTimeout(timer);
        }
      };
      httpServer.on("upgrade", upgrade);
      dispose = () => {
        if (disposed) return;
        disposed = true;
        httpServer.off("upgrade", upgrade);
        httpServer.off("close", dispose);
        for (const socket of sockets.clients) socket.terminate();
        sockets.close();
      };
      httpServer.once("close", dispose);
    },
    closeBundle() { dispose(); },
  };
}
