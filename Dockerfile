FROM node:22-bookworm-slim AS frontend
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY index.html vite.config.ts tsconfig.json tailwind.config.cjs postcss.config.cjs ./
COPY public ./public
COPY src ./src
RUN npm run build

# Build FFmpeg from the same signed Debian source package as Stage 12.01.
# Native demuxers, decoders, parsers and muxers remain enabled for media probing.
# External rendering, device and network stacks are unnecessary for local extraction.
FROM python:3.13-slim-bookworm AS ffmpeg-build
ARG FFMPEG_SOURCE_VERSION=7:5.1.9-0+deb12u1
ARG FFMPEG_BUILD_JOBS=4
WORKDIR /build
RUN sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends build-essential pkg-config nasm zlib1g-dev libbz2-dev liblzma-dev \
    && apt-get source "ffmpeg=${FFMPEG_SOURCE_VERSION}"
RUN cd ffmpeg-* \
    && ./configure --prefix=/opt/script-ffmpeg --disable-autodetect --disable-network \
        --disable-doc --disable-debug --disable-ffplay --disable-static --enable-shared \
        --disable-hwaccels --enable-pthreads --enable-zlib --enable-bzlib --enable-lzma \
        --disable-indevs --enable-indev=lavfi --disable-outdevs \
        --disable-encoders --enable-encoder=srt,ass,ssa,movtext,webvtt,text,ffv1,mpeg4,wrapped_avframe \
        --disable-filters --enable-filter=abuffer,abuffersink,buffer,buffersink,format,aformat,color,scale,null,anull,trim,atrim,setpts,asetpts,setsar,setdar,aresample \
    && make -j"${FFMPEG_BUILD_JOBS}" \
    && make install \
    && mkdir -p /opt/script-ffmpeg/licenses \
    && cp LICENSE.md COPYING.LGPLv2.1 COPYING.LGPLv3 debian/copyright /opt/script-ffmpeg/licenses/ \
    && rm -rf /opt/script-ffmpeg/lib/pkgconfig

FROM python:3.13-slim-bookworm AS runtime
LABEL org.opencontainers.image.version="1.1.2"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 SCRIPT_DATA_DIR=/app-data SCRIPT_BACKUP_DIR=/backups SCRIPT_FRONTEND_DIR=/app/dist SCRIPT_MANAGED_VAULT=1 SCRIPT_ALLOW_LOCAL_SETUP=1
WORKDIR /app
COPY requirements-backend.txt ./
# Copy only installed runtime programs, shared libraries and license notices.
COPY --from=ffmpeg-build /opt/script-ffmpeg/bin/ /usr/local/bin/
COPY --from=ffmpeg-build /opt/script-ffmpeg/lib/ /usr/local/lib/
COPY --from=ffmpeg-build /opt/script-ffmpeg/licenses/ /usr/local/share/doc/script-ffmpeg/
RUN apt-get update && apt-get install -y --no-install-recommends zlib1g libbz2-1.0 liblzma5 \
    && rm -rf /var/lib/apt/lists/* \
    && ldconfig \
    && ffmpeg -version && ffprobe -version \
    && pip install --no-cache-dir -r requirements-backend.txt \
    && groupadd -g 1000 script && useradd -u 1000 -g script -M script \
    && mkdir -p /app-data /backups && chown script:script /app-data /backups && chmod 700 /app-data /backups
COPY script_backend ./script_backend
COPY script_engine ./script_engine
COPY --from=frontend /src/dist ./dist
USER script
EXPOSE 5151
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:5151/api/v1/ready',timeout=4).close()"]
CMD ["python","-m","script_backend","--host","0.0.0.0","--port","5151"]
