# The official PostGIS image, with Debian's published security updates applied.
#
# PostgreSQL may move to the latest minor release of its major version: minor releases
# only fix bugs and security issues, and keep the on-disk format and extension ABI.
#
# PostGIS is held at the version the image ships. Its extension scripts and shared
# library come in separate packages, and an upgrade here can update one without the
# other (apt "keeps back" packages that need new dependencies); the database then refuses
# to load the extension. PostGIS moves only with a newer postgis/postgis tag.
FROM postgis/postgis:18-3.7@sha256:5444531ee802df86c55f9c9b36f95b1c56b99768278c48105e9e927fe8359a7a
RUN apt-mark hold $(dpkg-query -W -f '${Package}\n' | grep -E '^postgresql-[0-9]+-postgis') \
    && apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
