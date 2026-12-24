FROM alpine:3.22
COPY --from=ghcr.io/opentofu/opentofu:1.13.13-minimal /usr/local/bin/tofu /usr/local/bin/tofu
ENV TF_IN_AUTOMATION=1
WORKDIR /work/infra/public
COPY infra/public/provider.tf infra/public/.terraform.lock.hc[l] ./
RUN tofu init -input=false -no-color -backend=false
COPY infra/public ./
COPY build/medroute.zip /work/build/medroute.zip
ENTRYPOINT ["tofu"]
