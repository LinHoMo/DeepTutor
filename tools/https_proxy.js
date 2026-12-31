'use strict';
// Local HTTPS reverse proxy for DeepTutor Web (3782) so browsers on phones /
// EasyTier clients get a secure context and can use microphone recording.
// Listens on 3443, uses the local CA-signed certificate in data/certs/web.

const fs = require('fs');
const path = require('path');
const http = require('http');
const https = require('https');

const ROOT = path.resolve(__dirname, '..');
const CERT_DIR = path.join(ROOT, 'data', 'certs', 'web');
const CONFIG_PATH = path.join(CERT_DIR, 'web-config.json');
const config = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8'));
const targetHost = config.targetHost || '127.0.0.1';
const targetPort = Number(config.targetPort || 3782);
const port = Number(config.port || 3443);
const listenHost = config.listenHost || '0.0.0.0';
const caFile = path.join(CERT_DIR, 'DeepTutorCA.cer');

const server = https.createServer(
  {
    pfx: fs.readFileSync(path.join(CERT_DIR, 'web.pfx')),
    passphrase: config.passphrase,
  },
  (req, res) => {
    // Allow a phone to fetch the local CA certificate over HTTPS.
    if (req.url === '/__deeptutor_ca.cer') {
      try {
        const cert = fs.readFileSync(caFile);
        res.writeHead(200, {
          'Content-Type': 'application/x-x509-ca-cert',
          'Content-Disposition': 'attachment; filename="DeepTutorCA.cer"',
          'Cache-Control': 'no-store',
        });
        res.end(cert);
      } catch (err) {
        res.writeHead(500, { 'Content-Type': 'text/plain' });
        res.end('CA certificate not found');
      }
      return;
    }

    const headers = { ...req.headers };
    headers.host = `${targetHost}:${targetPort}`;
    headers['x-forwarded-proto'] = 'https';
    headers['x-forwarded-port'] = String(port);
    const remote = req.socket.remoteAddress || '';
    headers['x-forwarded-for'] = headers['x-forwarded-for']
      ? `${headers['x-forwarded-for']}, ${remote}`
      : remote;

    const upstream = http.request(
      {
        host: targetHost,
        port: targetPort,
        method: req.method,
        path: req.url,
        headers,
      },
      (upRes) => {
        res.writeHead(upRes.statusCode || 502, upRes.headers);
        upRes.pipe(res);
      }
    );
    upstream.on('error', (err) => {
      if (!res.headersSent) {
        res.writeHead(502, { 'Content-Type': 'application/json; charset=utf-8' });
      }
      if (!res.writableEnded) {
        res.end(JSON.stringify({ error: 'bad_gateway', detail: String(err.message || err) }));
      }
    });
    req.on('aborted', () => upstream.destroy());
    req.pipe(upstream);
  }
);

// Forward WebSocket upgrades if the Web UI ever uses them.
server.on('upgrade', (req, socket, head) => {
  const headers = { ...req.headers };
  headers.host = `${targetHost}:${targetPort}`;
  const upstream = http.request({
    host: targetHost,
    port: targetPort,
    method: req.method,
    path: req.url,
    headers,
  });
  upstream.on('upgrade', (upRes, upSocket, upHead) => {
    let raw = `HTTP/1.1 ${upRes.statusCode} ${upRes.statusMessage}\r\n`;
    for (let i = 0; i < upRes.rawHeaders.length; i += 2) {
      raw += `${upRes.rawHeaders[i]}: ${upRes.rawHeaders[i + 1]}\r\n`;
    }
    raw += '\r\n';
    socket.write(raw);
    if (upHead && upHead.length) socket.write(upHead);
    if (head && head.length) upSocket.write(head);
    upSocket.pipe(socket);
    socket.pipe(upSocket);
  });
  upstream.on('error', () => socket.destroy());
  upstream.on('response', (upRes) => {
    let raw = `HTTP/1.1 ${upRes.statusCode} ${upRes.statusMessage}\r\n`;
    for (let i = 0; i < upRes.rawHeaders.length; i += 2) {
      raw += `${upRes.rawHeaders[i]}: ${upRes.rawHeaders[i + 1]}\r\n`;
    }
    raw += '\r\n';
    socket.write(raw);
    upRes.pipe(socket);
    upstream.end();
  });
  socket.on('error', () => upstream.destroy());
  upstream.end();
});

server.requestTimeout = 0;
server.headersTimeout = 60000;
server.keepAliveTimeout = 65000;

server.listen(port, listenHost, () => {
  console.log(`[DeepTutor HTTPS] https://${listenHost}:${port} -> http://${targetHost}:${targetPort}`);
});

server.on('error', (err) => {
  console.error('[DeepTutor HTTPS] server error:', err);
  process.exitCode = 1;
});