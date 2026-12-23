# The image the server runs in.
#
# Two stages, because the toolchain is 400 MB and the thing it makes is one static file.
# The runtime stage is not `scratch`: the server talks TLS to two paid endpoints, and a
# binary with no certificate store passes every test in this repository -- the suite is
# all plain HTTP to localhost -- and then fails every handshake in production.
#
# A podcast needs nothing else: advertising is removed by leaving whole MP3 frames out, in
# process. The rest is for YouTube alone -- yt-dlp to download, deno for it to run
# YouTube's player code with, and ffmpeg, because there is no MP3 there and no picture.
#
# The build stage runs on the builder's own platform and cross-compiles, so the arm64
# image is made by a native Go toolchain rather than one running under emulation.
FROM --platform=$BUILDPLATFORM golang:1.23-alpine AS build
ARG TARGETOS TARGETARCH
WORKDIR /src
COPY go.mod ./
COPY cmd ./cmd
COPY internal ./internal
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /podclean ./cmd/podclean

FROM alpine:3.22

# YouTube changes and yt-dlp follows: when every video starts to fail, this is the line to
# move. Pinned, because an image has to be the same one tomorrow; checked against the sums
# its release publishes.
ARG YTDLP=2026.12.12
RUN apk add --no-cache ca-certificates deno ffmpeg \
 && case "$(apk --print-arch)" in aarch64) f=yt-dlp_musllinux_aarch64 ;; *) f=yt-dlp_musllinux ;; esac \
 && cd /tmp && at="https://github.com/yt-dlp/yt-dlp/releases/download/$YTDLP" \
 && wget -q "$at/$f" "$at/SHA2-256SUMS" \
 && grep " $f\$" SHA2-256SUMS | sha256sum -c \
 && install -m 755 "$f" /usr/local/bin/yt-dlp && rm "$f" SHA2-256SUMS \
 && adduser -D -u 1000 -h /var/lib/podclean podclean
COPY --from=build /podclean /usr/local/bin/podclean

# Where produced episodes live. One directory per episode, each about the size of the
# original, and nothing deletes them -- so this wants to be a volume that survives the
# container, or every episode is produced and paid for again.
ENV PODCLEANER_STORE_ROOT=/var/lib/podclean
VOLUME ["/var/lib/podclean"]
EXPOSE 8080

# What this binary was built from, so that `./run health` can answer "is the running
# server the checkout?" by comparing content rather than timestamps. A cached rebuild
# keeps the image's creation time, so a clock can say a fresh image is stale and no
# rebuild can ever clear it; a digest of the sources cannot.
ARG SOURCE_DIGEST=unknown
LABEL org.podclean.source=$SOURCE_DIGEST

USER podclean
ENTRYPOINT ["/usr/local/bin/podclean"]
