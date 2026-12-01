FROM node:22-bookworm-slim AS dependencies
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM dependencies AS build
COPY . .
RUN npm run build

FROM node:22-bookworm-slim AS runner
ENV NODE_ENV=production \
    HOSTNAME=0.0.0.0 \
    PORT=3000
WORKDIR /app
RUN mkdir -p /app/.cache/images && chown -R node:node /app/.cache

COPY --from=build --chown=node:node /app/.next ./.next
COPY --from=build --chown=node:node /app/node_modules ./node_modules
COPY --chown=node:node package.json next.config.ts ./
COPY --chown=node:node public ./public
COPY --chown=node:node sql ./sql
COPY --chown=node:node scripts ./scripts

USER node
EXPOSE 3000
CMD ["sh", "-c", "npm run db:migrate && npm start"]
