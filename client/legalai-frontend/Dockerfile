FROM node:22-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm install
COPY . .
ARG VITE_API_URL=http://localhost:8081/api/v1
RUN VITE_API_URL=$VITE_API_URL npm run build

FROM node:22-alpine
WORKDIR /app
COPY --from=build /app/.output /app/.output
COPY --from=build /app/package.json /app/package.json
EXPOSE 3000
ENV PORT=3000
CMD ["node", ".output/server/index.mjs"]
