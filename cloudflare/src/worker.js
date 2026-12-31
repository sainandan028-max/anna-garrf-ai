// Cloudflare Worker gateway for Anna GARRF AI FastAPI Container
// Preserves sir's existing Workers untouched; deploys as separate staging gateway.
import { Container, getContainer } from "@cloudflare/containers";

export class AnnaBackendContainer extends Container {
  defaultPort = 8000;
  sleepAfter = "10m";
  envVars = {
    DEPLOYMENT_PROFILE: "cloud_hosted",
  };
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const origin = request.headers.get("Origin") || "";
    const allowedOrigins = [
      env.ALLOWED_ORIGIN || "https://garrf.in",
      "https://www.garrf.in",
      "http://127.0.0.1:8000",
      "http://localhost:8000",
    ];

    if (request.method === "OPTIONS") {
      const allowOrigin = allowedOrigins.includes(origin) ? origin : allowedOrigins[0];
      return new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": allowOrigin,
          "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
          "Access-Control-Allow-Headers": "Content-Type, Authorization",
          "Access-Control-Max-Age": "600",
        },
      });
    }

    if (url.pathname.startsWith("/api/") || url.pathname === "/docs" || url.pathname === "/openapi.json") {
      const container = getContainer(env.ANNA_BACKEND, "default-session-router");
      const resp = await container.fetch(request);
      if (origin && allowedOrigins.includes(origin)) {
        const cloned = new Response(resp.body, resp);
        cloned.headers.set("Access-Control-Allow-Origin", origin);
        return cloned;
      }
      return resp;
    }

    return new Response(
      JSON.stringify({
        service: "Anna GARRF AI Gateway",
        health: "/api/health",
      }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );
  },
};
