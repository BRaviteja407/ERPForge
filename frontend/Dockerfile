FROM node:20-alpine

WORKDIR /app

COPY frontend/package.json /app/package.json
RUN npm install

COPY frontend /app

ENV HOST=0.0.0.0
EXPOSE 5173

CMD ["npm", "run", "dev"]
