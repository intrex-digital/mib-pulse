FROM node:26.15.1-alpine3.25 AS frontend-build

WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM nginx:1.30.0-alpine

RUN rm /etc/nginx/conf.d/default.conf
RUN chown -R nginx:nginx /var/cache/nginx
COPY deploy/nginx/nginx.conf /etc/nginx/nginx.conf
COPY deploy/nginx/site.conf /etc/nginx/conf.d/default.conf
COPY --from=frontend-build /frontend/dist/ /usr/share/nginx/html/

USER nginx

ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]

EXPOSE 8080
