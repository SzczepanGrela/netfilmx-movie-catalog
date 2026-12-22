ARG CANDIDATE_IMAGE
FROM ${CANDIDATE_IMAGE} AS candidate
FROM mcr.microsoft.com/dotnet/sdk:10.0.402-noble@sha256:747cbade5bfd918a175ac32f8f1d931edec2c7d0d5397a3de72eaef1ac1f66d2 AS tools
WORKDIR /tools
COPY --from=candidate /app/*.dll /candidate/
COPY qualification/CatalogueRecovery/ ./
RUN mkdir /empty-feed && dotnet restore --source /empty-feed \
    && dotnet publish --no-restore -c Release -o /qualification
FROM candidate
COPY --from=tools /qualification /qualification
ENTRYPOINT ["dotnet", "/qualification/CatalogueRecovery.dll"]
