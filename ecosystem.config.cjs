// PM2 process config for NotesMCP web server.
// Use `pm2 start ecosystem.config.cjs` to launch under PM2.
module.exports = {
  apps: [
    {
      name: "notesmcp-web",
      script: "uv",
      args: "run notesmcp --web",
      cwd: __dirname,
      interpreter: "none",
      autorestart: true,
      max_restarts: 10,
      min_uptime: "10s",
      env: {
        NOTESMCP_WEB_HOST: "127.0.0.1",
        NOTESMCP_WEB_PORT: "8765",
      },
      out_file: "./logs/pm2-out.log",
      error_file: "./logs/pm2-err.log",
      merge_logs: true,
      time: true,
    },
  ],
};
