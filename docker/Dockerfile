# Music Assistant with the Radio 357 provider baked in.
#
# Community providers normally install from the catalog index; until this one is
# listed, this image puts it in the server's own providers package. Rebuild after
# every Music Assistant upgrade, and pin the base tag instead of tracking a
# moving channel.
ARG BASE=ghcr.io/music-assistant/server:nightly
FROM ${BASE}

COPY radio357 \
     /app/venv/lib/python3.14/site-packages/music_assistant/providers/radio357

# A provider copied in by hand is loaded as built-in, and the server reads
# strings.json only for community providers; merge the texts into its own English
# bundle so the setup form shows labels and descriptions instead of keys.
COPY docker/merge_strings.py /tmp/merge_strings.py
RUN /app/venv/bin/python /tmp/merge_strings.py \
        /app/venv/lib/python3.14/site-packages/music_assistant/providers/radio357 \
        /app/venv/lib/python3.14/site-packages/music_assistant/translations/en.json \
        radio357 \
    && rm /tmp/merge_strings.py
