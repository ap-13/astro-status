# Services, test queries, policies and alternatives

Tested with scripts on 24 December 2026, 04:03 to 04:39 UTC, from Taiwan, over a home connection and a university network. This is a snapshot of about half an hour, not a record of how long anything has been failing.

The queries below are the ones used that morning, mostly on the quasar 3C 273. The checker's own queries are in [services.json](services.json), and how often it sends them is in the [README](README.md). They differ where the first version asked for the same value it was looking for, which an error page could repeat.

"Upload join" means: upload a one-row table holding a position, and match it within 2 arcsec.

## CDS, Strasbourg

The checker doesn't contact CDS's own servers while CDS recovers. These results are from that one morning. The mirrors are checked.

Official notice: https://cds.unistra.fr/ (last updated 7 December 2026). Incident first announced 28 October 2026 on CDS's Bluesky account. HiPS, MocServer and hips2fits restored 27 November.

### CDS X-Match
- Endpoint: `POST http://cdsxmatch.u-strasbg.fr/xmatch/api/v1/sync`
- Test: `request=xmatch, distMaxArcsec=2, RESPONSEFORMAT=csv, colRA1=ra, colDec1=dec, cat2=vizier:II/246/out`, `cat1` = CSV `id,ra,dec / 1,187.2779154,2.0523883`. Expect `12290669`.
- Result: connection timed out on every attempt, both routes. The notice lists it as unavailable.
- Policy: at most 2 million result rows and a 180 arcsec radius (seen in a search extract of CDS's API-limitations page; the page itself is on the server that is down). No request rate found.
- Alternatives: MAST cross-match; GAVO TAP upload; TOPCAT or Aladin Desktop for files you already have.

### VizieR
- Endpoint: `https://vizier.cds.unistra.fr/viz-bin/asu-tsv`
- Test: `?-source=II/246/out&-c=187.2779154%2B2.0523883&-c.rs=3&-out.max=1&-out=_RAJ2000&-out=_DEJ2000`. Expect a row at 187.27, +2.05.
- Result: 404, CDS's own "This page is currently unavailable".
- Policy: no rate limit found.
- Mirrors, same query:

| Mirror | 2MASS | Gaia DR3 (I/355) | Pan-STARRS (II/349) | Time |
| --- | --- | --- | --- | --- |
| vizier.cfa.harvard.edu | yes | yes | yes | 3 to 7 s |
| vizier.idia.ac.za | yes | yes, but slow (16.6 s; two earlier tries hit a 16 s limit) | no row for 3C 273, twice | 10 to 17 s |
| vizier.nao.ac.jp | never connected, either route | | | |
| vizier.china-vo.org | one reply, a database error; otherwise timed out | | | |

The CfA mirror refuses queries that send a list of positions, so it can't stand in for X-Match.

### TAPVizieR
- Endpoint: `https://tapvizier.cds.unistra.fr/TAPVizieR/tap/sync`
- Test: `SELECT TOP 1 RAJ2000 FROM "II/246/out" WHERE "2MASS"='12290669+0203085'`
- Result: connection timed out, both routes.
- Policy: none found.
- Alternatives: no mirror found (CfA and IDIA both return 404 at that path). GAVO for Gaia; the CfA VizieR mirror for other catalogues, without ADQL.

### SIMBAD
- Endpoint: `https://simbad.cds.unistra.fr/simbad/sim-tap/sync`
- Test: `SELECT b.main_id, b.ra, b.dec FROM basic AS b JOIN ident AS i ON i.oidref=b.oid WHERE i.id='3C 273'`
- Result: 404, "currently unavailable".
- Policy: above about 5 to 10 queries a second you are blocked for up to an hour (astroquery documentation).
- Alternatives: `simbad.idia.ac.za` works, 1.6 to 2.6 s, and matched five uploaded positions in one query. `simbad.cfa.harvard.edu` accepted connections but never answered (8 of 8 attempts); its data stop at 14 October 2026. NED for galaxies and quasars.

### Sesame
- Endpoint: `https://cds.unistra.fr/cgi-bin/nph-sesame/-oxp/S?3C273`. Expect `187.2779`.
- Result: works, 2 to 9 s, but only because CDS redirects it to the CfA copy.
- Policy: none found; keep to SIMBAD's limit.
- Alternatives: `https://vizier.idia.ac.za/viz-bin/nph-sesame/` (works, about 2.5 s); NED for extragalactic names.

### Aladin / HiPS
- Endpoint: `https://alasky.cds.unistra.fr/DSS/DSSColor/properties`. Expect `hips_tile_format`.
- Result: works, 1 to 6 s. One image tile, hips2fits and MocServer also answered.
- Policy: none found.
- Alternatives: not tested. CDS says alaskybis.cds.unistra.fr is not back yet.

## Gaia

### ESA Gaia archive
- Endpoint: `https://gea.esac.esa.int/tap-server/tap/sync`
- Test: `SELECT source_id FROM gaiadr3.gaia_source WHERE source_id=3700386905605055360`
- Result: overloaded. Plain one-row queries sometimes worked, in 7 to 20 s. The upload join failed 4 of 4: refused with "Server overloaded: … maximum number of synchronous queued jobs (150) reached", or timed out. DR4 is open and returned a row.
- Notices: https://www.cosmos.esa.int/web/gaia/news. The 25 November to 2 December downtime is over.
- Policy, without an account: 60 s per synchronous query, 1 min asynchronous, 50,000 rows. The queue of 150 is shared by all anonymous users. A free account gets 120 min asynchronous and unlimited rows.
- Alternatives: GAVO, MAST, then Gaia@AIP and Gaia@ARI once they recover.

### Gaia@AIP
- Endpoint: `https://gaia.aip.de/tap/sync`. Same query as ESA.
- Result: 503 "no available server", 7 of 7, both routes, DR3 and DR4. The website loads, and its availability page says "service is accepting queries".
- Policy: robots.txt closes only `/query/`. Uploads to 10 MB. Job queues of 30 s, 5 min and 2 h.
- Alternatives: GAVO, MAST, ESA.

### Gaia@ARI
- Endpoint: `https://gaia.ari.uni-heidelberg.de/tap/sync`. Same query.
- Result: the website loads; TAP and cone search never answered (8 of 8, both routes).
- Policy: robots.txt asks automated clients to stay out of `/tap/`, `/cone/`, `/singlesource/` and `/timeseries/`. No written limits found. We sent these 8 requests before reading its robots.txt, which was our mistake. The checker leaves it alone.
- Alternatives: GAVO, MAST, ESA.

### GAVO
- Endpoint: `https://dc.g-vo.org/tap/sync`
- Test: upload join, `SELECT TOP 1 u.id, g.source_id FROM TAP_UPLOAD.t AS u JOIN gaia.dr3lite AS g ON DISTANCE(POINT('ICRS',u.ra,u.dec),POINT('ICRS',g.ra,g.dec))<0.000556`
- Result: works, 4 to 9 s, both routes, Gaia DR3 and DR4.
- Policy: uploads to 20 MB; 20 s default run time; 20,000 rows by default, 16 million at most. robots.txt leaves `/tap` open.
- Limits as an alternative: the Gaia tables are "lite" versions with fewer columns.

## US and Canadian archives

### MAST
- Endpoint: `POST https://mast.stsci.edu/api/v0/invoke`
- Test: service `Mast.GaiaDR3.Crossmatch`, one position, radius 0.000556 deg. Expect the source_id.
- Result: works, 1 to 6 s, both routes. `Mast.Tic.Crossmatch` worked too. The first request of the session, a different one, timed out at 25 s.
- Policy: results to about 500,000 rows. The API is documented for scripts, though robots.txt closes the site to general crawlers.
- Alternatives: GAVO for Gaia.

### IRSA
- Endpoint: `https://irsa.ipac.caltech.edu/TAP/sync`
- Test: `SELECT TOP 1 designation FROM fp_psc WHERE CONTAINS(POINT('ICRS',ra,dec),CIRCLE('ICRS',187.2779154,2.0523883,0.000556))=1`
- Result: very slow. 20 to 21 s from the university, timed out from home. The upload join timed out at 40 s. Its availability page says "services work properly".
- Policy: no rate found; robots.txt leaves `/TAP` open.
- Alternatives: 2MASS from the CfA VizieR mirror (3 to 6 s).

### NED
- Endpoint: `POST https://ned.ipac.caltech.edu/srs/ObjectLookup`, `json={"name":{"v":"3C 273"}}`. Expect `187.2779`.
- Result: works, about 1 s.
- Policy: one query a second, a second's wait after each reply, no parallel queries. NED asks people who run automated systems to contact its helpdesk, so the checker leaves it alone. https://ned.ipac.caltech.edu/help/guidelines_auto.html
- Alternatives: SIMBAD at IDIA.

### SDSS
- Endpoint: `https://skyserver.sdss.org/dr20/SkyServerWS/SearchTools/SqlSearch` (DR20 is current)
- Test: `SELECT TOP 1 objID, ra, dec FROM PhotoPrimary WHERE objID=1237648720693755918`, `format=json`
- Result: intermittent. 4 of 17 from home, taking 4 to 12 s; 0 of 4 from the university, which never connected.
- Policy: 60 queries a minute, from a search extract of the old DR9 help page. The current page could not be reached.
- Alternatives: not tested.

### CADC
We don't test CADC. Use its official status page: https://cadc.statuspage.io/

### Astro Data Lab
- Endpoint: `https://datalab.noirlab.edu/tap/sync`
- Test: `SELECT source_id FROM gaia_dr3.gaia_source WHERE source_id=3700386905605055360`. If it fails, one cone search at `/scs/gaia_dr3/gaia_source` to tell "unreachable" from "queries fail".
- Result: TAP worked once (4.8 s), then timed out three times. The cone search works, 1 to 6 s.
- Policy: none found.
- Alternatives: GAVO or MAST for Gaia.

## Literature

### SciX (formerly ADS)
ADS became SciX on 16 November 2026: https://scixplorer.org. We don't check it, because a real search needs a personal token.

### arXiv
- Endpoint: `https://export.arxiv.org/api/query?id_list=2208.00211&max_results=1`. Expect `2208.00211`.
- Result: works, 0.4 to 2.3 s. The first request took 13.7 s.
- Policy: one request every three seconds, one connection. The API terms allow this use; robots.txt on that host closes it to crawlers. https://info.arxiv.org/help/api/tou.html
- Alternatives: SciX.

## Official status pages

- **CDS**: the notice on https://cds.unistra.fr/, for all its services.
- **arXiv**: https://status.arxiv.org/. A plain page with no documented feed, so the board links to it.
- **CADC**: https://cadc.statuspage.io/. It documents a feed, but its robots.txt closes `/api/`, so the board only links to the page.
- **SciX (formerly ADS)**: it has a status page. The address is still to be added.
- **ESA Gaia**: no status page found, but downtime is announced at https://www.cosmos.esa.int/web/gaia/news.
- **SDSS**: https://www.sdss.org/dr20/data_access/status/ lists its systems. The copy read on 24 December didn't say whether they were up.
- **GAVO, Gaia@AIP, Gaia@ARI, MAST, IRSA, NED, Astro Data Lab**: none found.

## Existing monitors

- **NASA NAVO Monitor**, https://heasarc.gsfc.nasa.gov/vo/monitor. Live and broad. Its latest run, stamped 23 December 23:07 with no time zone, marks CDS, AIP, SDSS, IRSA and NED, among others, as failing at least one test, and GAVO and MAST as passing. HEASARC's robots.txt closes `/vo/` to automated clients, and I found no data feed. So: link to it, don't fetch it.
- **Euro-VO**: I found its registry, not a public uptime monitor.
- **Availability endpoints** (`/tap/availability`) are not enough by themselves. AIP's and IRSA's both report healthy while queries fail or crawl.

## GitHub schedules

Runs can be delayed or dropped when GitHub is busy, most of all at the start of the hour, so schedule at odd minutes. In a public repository they are disabled after 60 days without activity. The shortest interval is 5 minutes.
