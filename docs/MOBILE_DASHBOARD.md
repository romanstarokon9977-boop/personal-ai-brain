# Mobile browser dashboard

Start Brain and enter:

    панель web

Brain prints a one-time URL. Open it in the browser on the same phone. The
dashboard is read-only and refreshes every 15 seconds. Stop it with:

    панель остановить

## Security

- HTTP server binds only to 127.0.0.1; non-loopback bind requests are rejected.
- Each session uses a random in-memory bearer token. The token is not persisted.
- Every request requires the token and an expected loopback Host header.
- The API exposes an allowlisted aggregate status snapshot only. It does not
  return prompts, memory text, task titles, paths, tool arguments or secrets.
- No POST/OPTIONS actions, CORS permission, external fonts, scripts or assets.
- Responses use no-store, no-referrer, CSP, nosniff and frame-denial headers.
- The token is displayed in the Termux terminal. Do not share the URL.

The dashboard is intended for a browser on the same Android device. It is not
a LAN dashboard and is not a replacement for the CLI.
