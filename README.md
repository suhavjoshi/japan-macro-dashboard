# Japan Macro Dashboard

An automatically refreshing dashboard of Japan's economy, built for an International Finance class.
It covers monetary policy normalization, the yen and inflation, and pulls only from primary or official sources.

**Live dashboard:** `https://<your-username>.github.io/<repo-name>/` (after setup below)

## Indicators

| # | Chart | Series (code) | Source | Freq. | Units | Transformation |
|---|---|---|---|---|---|---|
| 1 | Short-term rates | BoJ uncollateralized overnight call rate, avg (`FM01/STRDCLUCON`); US effective fed funds rate (EFFR) | Bank of Japan API; NY Fed API | Daily | % p.a. | None |
| 2 | Rate differential | EFFR minus BoJ call rate | Derived from 1 | Monthly | pp | Monthly averages, then difference |
| 3 | USD/JPY | Spot rate at 17:00 JST, Tokyo (`FM08/FXERD04`) | Bank of Japan API | Daily | JPY per USD | None. **Up = weaker yen** |
| 4 | Effective exchange rates | REER (`FM09/FX180110002`), NEER (`FM09/FX180110001`) | Bank of Japan API | Monthly | Index, 2020 = 100 | None. **Up = stronger yen** |
| 5 | CPI inflation | All items; excl. food & energy (OECD `DF_PRICES_C2018_ALL`, `JPN.M.N.CPI.PA._T.N.GY` / `_TXCP01_NRG`) | OECD (orig. Statistics Bureau of Japan) | Monthly | % y/y | Published y/y (official 2025 base). Cross-check: recomputed from the index (`IX`) as 100 × (I_t / I_t-12 − 1); gap reported on the chart |
| 6 | JGB yields | 2-year and 10-year benchmark yields | Ministry of Finance Japan (CSV) | Daily | % p.a. | None |
| 7 | Real GDP growth | q/q SA (`G1`) and y/y (`GY`), OECD `DF_QNA_EXPENDITURE_GROWTH_OECD` | OECD (orig. Cabinet Office) | Quarterly | % | As published |

Sample: January 2016 to the latest observation. That covers negative rates (2016), yield-curve control, the 2022 yen slide, the 2024 exit and the 2025–26 hiking cycle.

## How the refresh works

- `.github/workflows/refresh.yml` runs **every day at 10:30 JST (01:30 UTC)**. You can also run it on demand with **Actions → Refresh Japan dashboard → Run workflow**.
- `scripts/refresh.py` (Python standard library only) downloads every series, applies the transformations and writes:
  - `docs/data/dashboard.json`: all data and metadata
  - `docs/data/series/<id>.csv`: one CSV per series, used for verification
  - `docs/data/refresh_log.csv`: one row per series per run (the refresh evidence)
  - `docs/index.html`: the dashboard
- The run commits the new files and publishes `docs/` to GitHub Pages. Each run's **Summary** page shows the full refresh log.
- If a source fails, the dashboard keeps the last good data for that series, marks it *stale*, shows a warning badge and does **not** advance "Last successful refresh".

## Setup (one time)

1. Create a new **public** GitHub repository and upload the contents of this folder, including the hidden `.github` folder.
2. Go to **Settings → Pages → Build and deployment → Source** and choose **GitHub Actions**.
3. Go to **Settings → Actions → General → Workflow permissions** and choose **Read and write permissions**.
4. Go to **Actions** and enable workflows if prompted. Then open **Refresh Japan dashboard → Run workflow**.
5. When the run turns green, the dashboard URL appears on the run page under the deploy step.

## Offline test

```bash
python tests/make_fixtures.py /tmp/fx      # synthetic responses in each API's real format
python scripts/refresh.py --fixtures /tmp/fx
```

Delete the generated `docs/` folder before you push. The test data is synthetic.

## Credits

This service uses the API provided by the "Bank of Japan Time-Series Data Search." The Bank of Japan does not guarantee the content of the service.
Other data: Ministry of Finance Japan; OECD Data Explorer; Federal Reserve Bank of New York.
