"""OurTaiko's public API v2. Both chart sources are served by the one site."""
SITE_URL = "https://net.ourtaiko.org"
API_ROOT = SITE_URL + "/api/v2"
OFFICIAL_API = API_ROOT + "/sources/official"
FANMADE_API = API_ROOT + "/sources/fanmade"
# Names where the site's files are downloaded from: the mirror for mainland China, else its CDN.
DISTRIBUTION_API = API_ROOT + "/distribution/source"
