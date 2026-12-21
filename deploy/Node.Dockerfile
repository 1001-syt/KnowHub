FROM node:24.24.0-bookworm-slim AS deps
WORKDIR /srv
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm install -g pnpm@9.15.2
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc tsconfig.json ./
COPY web/package.json web/
COPY agent-runtime/package.json agent-runtime/
RUN pnpm install --frozen-lockfile
COPY contracts contracts
FROM deps AS runtime
COPY agent-runtime agent-runtime
RUN pnpm --filter @knowhub/agent-runtime build
USER node
CMD ["node","agent-runtime/dist/main.js"]
FROM deps AS web
COPY web web
RUN pnpm --filter @knowhub/web build
USER node
WORKDIR /srv/web
CMD ["node","../node_modules/next/dist/bin/next","start","-H","0.0.0.0"]
