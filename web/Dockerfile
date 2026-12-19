FROM node:22-alpine AS builder

WORKDIR /web

ARG NEXT_PUBLIC_API_BASE=http://localhost:8000
ENV NEXT_PUBLIC_API_BASE=${NEXT_PUBLIC_API_BASE}

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM node:22-alpine AS runner

WORKDIR /web
ENV NODE_ENV=production \
    PORT=3000

COPY --from=builder /web/package.json /web/package-lock.json ./
COPY --from=builder /web/node_modules ./node_modules
COPY --from=builder /web/.next ./.next

EXPOSE 3000

CMD ["npm", "run", "start"]
