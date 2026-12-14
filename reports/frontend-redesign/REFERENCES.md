# MZ제조기 redesign: design reference draft

- Checked: 2026-12-14 (all URLs below were requested on this date)
- Screens: **S1** 유행 음식 (two TOP 10 lists) · **S2** 시장·연관 분석 (scatter + co-occurrence network) · **S3** 전체 메뉴 (search/sort list) · **S4** 음식 상세 (headline number, main chart, tabs, data-info sheet)
- Constraints used for apply / don't-apply: real data only · no fake or inflated growth numbers · never merge different sources into one series · honest one-to-two-line empty states · accessibility (screen reader, not color-only, touch targets)
- How pages were read: WebFetch text extraction. Where WebFetch returned only a JS shell and robots.txt allowed it, I read the server HTML with curl (noted per entry). For wwit.design and toss.im I downloaded a few published screenshots to scratch, looked at them, and deleted them afterwards. No images or code are copied into this file, and the UI copy quoted is short.
- Not seen: anything behind login, paywall, or a bot challenge. Those entries say so, and no observations are claimed for them.

## Access summary

51 URLs attempted: **31 opened**, **7 partially** (listing or shell only), **13 failed or blocked**.

| # | Reference | Result | Screens |
|---|---|---|---|
| A | Google Trends, Trending now (KR) + help article | opened (list via raw HTML) | S1, S3 |
| B | Exploding Topics (home, food list, topic page) | opened (1 URL 404) | S1, S3, S4 |
| C | Melon 차트 TOP100 | opened | S1 |
| D | 토스증권 service page (toss.im) + its feature images | opened | S1, S4 |
| E | 호갱노노 단지 상세 chart (via wwit.design) | opened (screenshot viewed) | S4, S2 |
| F | 카카오페이 투자 수익률 chart (via wwit.design) | opened (screenshot viewed) | S4 |
| G | 네이버페이 지출분석 (via wwit.design) | opened (screenshot viewed) | S4, S1 |
| H | 네이버페이 bottom sheet + 지그재그 filter sheet (via wwit.design) | opened (screenshots viewed) | S4, S3 |
| I | 리볼트 empty search + 플랜핏 list (via wwit.design) | opened (screenshots viewed) | S3, S1 |
| J | wwit.design index/category pages | opened (file names only) | meta |
| K | Toss TDS Mobile: Tab, SegmentedControl, BottomSheet | opened | S4, S1, S3 |
| L | Apps in Toss consumer UX guide | opened | all |
| M | toss.tech "8 writing principles" | opened | all (copy) |
| N | tossfeed "why-securities-now" | opened | S4 |
| O | CEO스코어데일리 news on 토스증권 '최근 주가 흐름' | opened (secondary source) | S4 |
| P | Apple HIG Charts | HTML did not render; JSON source opened | S1, S2, S4 |
| Q | Apple HIG Charting data | HTML did not render; JSON source opened | S2, S3, S4 |
| R | NN/g Bottom sheets | opened | S4 |
| S | NN/g Empty states | opened | S1, S3 |
| T | Datawrapper Academy: custom lines in scatter plots | opened | S2 |
| U | data.europa.eu: labelling scatter plots | opened | S2 |
| V | Neo4j: making graphs accessible | opened | S2 |
| W | Orchard (Microsoft Research, EuroVis 2020) abstract | opened | S2 |
| X | Pinterest Trends | trends.pinterest.com failed; help article opened | S1, S4 |
| Y | TikTok Creative Center | Creative Center failed; help article opened | S1 |
| Z | Robinhood AAPL page | partially | S4 |
| AA | Refero | home failed; one article + one style page opened | S1, S4 (weak) |
| AB | Mobbin | partially (listings; screens require join) | none usable |
| AC | Page Flows | partially (landing; library paywalled) | none usable |
| AD | Dribbble | failed (empty body / HTTP 202 challenge) | none |
| AE | toss.im home, tossinvest.com stock page | partially / failed | none usable |
| AF | Naver DataLab | blocked | none |

---

## A. Google Trends: Trending now (Korea)

- URLs:
  - https://trends.google.com/trending?geo=KR — WebFetch returned only nav. robots.txt disallows only `/explore?` and `/trends/explore?`, so I read the server-rendered HTML with curl. **Opened.**
  - https://support.google.com/trends/answer/3076011?hl=en — **opened**
- Informs: S1, S3 (and S4 status wording)
- Observed patterns:
  1. Each row keeps **scale and change separate**: "20K+ searches" (bucketed volume) and "arrow_upward 1,000%" (growth "vs. predicted baseline"), plus a per-row mini chart exposed to screen readers as aria-label "Search interest graph". The compact list repeats rows as status → name → "20K+ searches · 21h ago".
  2. **Status words, not just color**: "Active" (still "searched more than usual") vs "Lasted" ("now back to their typical search volume"). The help article says the trend chart shows active trends in green and ended ones in gray, and that an ended trend "may re-emerge and become active once again".
  3. Filters: location; time window "Past 4 hours / 24 hours / 48 hours / 7 days"; a category list that includes "Food and Drink"; "Show active trends only"; sort "Title / Search volume / Recency / Relevance"; "Search trends" box; "Rows per page 25"; "1–25 of 163".
  4. "Trend breakdown" lists the query variants grouped into one trend, for example 실버팰리스 + "실버 팰리스".
  5. Freshness: the help article says data refreshes "on average every ten minutes" and shows an "Updated" timestamp.
- Apply:
  - Show the scale field (posts in 7 days) and the change field (growth score or status) separately in S1 rows.
  - Use data-derived status words with a text label.
  - Add a freshness line ("12월 14일 09:00 기준").
  - In S4 evidence, list the aliases merged into one food, like Trend breakdown.
  - In S3, sort by name / posts / recent, with a visible count.
- Don't apply:
  - The "% vs predicted baseline" number. Most KR rows read exactly "1,000%" (others 300%, 700%, 800%), so it looks capped or bucketed (my inference). A saturated percentage tells users nothing, and our growth score is not a percentage, so never format it as one.
  - Bucketed "20K+" volumes, when we have exact counts.

## B. Exploding Topics

- URLs:
  - https://explodingtopics.com/ — **opened**
  - https://explodingtopics.com/food-topics — **opened**
  - https://explodingtopics.com/topic/dubai-chocolate — **opened**
  - https://explodingtopics.com/topics-this-month — **failed (404)**
- Informs: S1, S3, S4
- Observed patterns:
  1. Card = name + "Search Volume" (for example 60,500) + "Growth" (for example +78%) + a sentence giving start volume, end volume and time window + "View Topic". The food list header reads "Ranked by Growth Rate" over a "Past 2 years" window, with numbered pagination.
  2. The topic page shows "Volume 450K", "Growth -71%" and the status "peaked" in lowercase under the number. **Decline is shown plainly.**
  3. Status vocabulary: Growth "Exploding / Regular / Peaked"; Speed "Exponential / Constant / Stationary"; Seasonality and Volatility "High / Medium / Low".
  4. Timeframe selector "3 months … 15 years" (default 2 years); "Export To CSV" and "Track Topic" next to the title.
  5. A cautionary case on the home page: "Kingsbom" shows "+2,500%" while its description says volume stayed under 100 searches. A small base inflates the percentage.
- Apply:
  - Write a one-sentence change summary with real start and end counts and the window, for example "지난 7일 312건 · 그 전 7일 120건".
  - Show "peaked" or declining foods honestly in 유행이 지속되는 음식 rather than hiding them.
  - In S3, state the sort basis in words, like "Ranked by Growth Rate".
- Don't apply:
  - Percentage growth on small bases. Show absolute counts, or suppress the change below a minimum count.
  - The "Forecast" label, since we have no forecast model.
  - Pro / Members-only gating. Several cards sit behind "Members Only".

## C. Melon 차트 TOP100

- URL: https://www.melon.com/chart/index.htm — **opened** (server text fully readable)
- Informs: S1
- Observed patterns:
  1. Columns are 순위 then 순위등락. The change is written as text with a step count: "단계 상승 7", "단계 하락 12", "순위 동일 0".
  2. The header shows the update time "2026.12.14 23:00", an hour selector "시간선택" and "새로고침".
  3. A "툴팁보기" control opens the method: the last-24-hours and last-1-hour mix, the streaming/download weights, hourly updates, and a 01:00–07:00 adjustment.
  4. **Change is deliberately omitted where it isn't comparable.** The tooltip says the 01:00 and 08:00 charts, where the weighting switches, show no rank-change information.
- Apply:
  - Rank change as a short visual ("▲7") with full screen-reader text ("7계단 상승").
  - Omit the change or sparkline when the previous window isn't comparable (first day, method change), and say so in one line. This is exactly our "only when comparable data exists" rule.
  - Put the method one tap away (our data-info sheet).
- Don't apply:
  - The 100-row dense table with per-row action buttons (듣기/담기/다운). Our lists are TOP 10 and read-only.

## D. 토스증권 public service page (toss.im)

- URL: https://toss.im/service/securities — **opened**. I also viewed the feature images embedded on that page (framerusercontent.com), downloaded temporarily and then deleted. robots.txt allows the path.
- Informs: S1, S4
- Observed patterns:
  1. "실시간 인기 주식 찾기" explains that ranks cover 거래대금, 거래량 and 급등·급락, and that changing the period shows "꾸준히 거래되는 종목". **Fast-rising vs sustained is the same split as our two lists.** The page notes the example stocks are fictional.
  2. The "실시간 차트" illustration row is a coloured rank number, a bold name, then a gray second line with price and signed change ("600,518원 -0.8%"), and a heart on the right. In this marketing art −0.8% is red and +0.6% is blue, so its colours are not reliable convention evidence.
  3. The AI signal cards show a header with an evidence count ("뉴스 6,557건 분석 중"), then rows of name + time-ago ("27분 전") + a short cause line + change in words ("2.2% 하락 >").
  4. Big stat figures carry a basis footnote ("2026년 7월 정상 계좌 기준"). Copy is 해요체 and short ("…찾았어요").
- Apply:
  - Two-line S1 row: name on line one; value plus signed change on line two.
  - Write the direction in words or a sign as well as colour ("하락", "▲").
  - Give every headline number a "기준" footnote.
  - In the S4 evidence tab, show a count of evidence items ("게시물 48건") and time-ago per item.
- Don't apply:
  - Causal one-liners ("~로 하락"). We can show what was posted in the same window, but we cannot assert cause.
  - Fictional example data in the product.

## E. 호갱노노 단지 상세 (via wwit.design)

- URL: https://wwit.design/component/chart (gallery). Screenshot viewed: `hogangnono/04_detail/hogangnono_detail_06_chart`. **Opened.**
- Informs: S4 (main), S2 (reference line)
- Observed patterns:
  1. **Two headline numbers, each with its own basis label and kept separate**: "최근 실거래 기준 1개월 평균 14억 2,000" (accent colour) next to "최근 1개월 매물 평균 15억 1,500" (black). Different sources are never blended into one figure.
  2. A segmented control "매매 | 전월세" plus a size dropdown sit above the number. Under the number, underline tabs read "최근 3년 / 전체 기간 / 매매/전세 / 비교(N)".
  3. Lines are **labelled directly at their right end** ("매매", "전세") instead of using a legend. The y-axis has 4 ticks (0, 5억, 10억, 15억) and x is in years.
  4. A sub-panel has a dashed average line labelled "평균 59.7%".
  5. A source and freshness line sits under the chart, "국토교통부에서 15분 전 확인", followed by a transaction table (계약일 / 가격 / 타입 / 층).
- Apply (S4):
  - A basis label above the headline number.
  - A source plus "N분 전 확인" line directly under the main chart.
  - Direct end-of-line labels.
  - Few, familiar ticks.
  - A raw-data table or list under the chart as the accessible and verifiable fallback.
- Apply (S2): a dashed median line with its value written on the line.
- Don't apply: overlaying two series on one chart. For us, different sources must be switched, not overlaid. 호갱노노 overlays 매매 and 전세, which share a unit; our sources don't share a meaning.

## F. 카카오페이 투자 수익률 (via wwit.design)

- URL: https://wwit.design/component/chart. Screenshot viewed: `kakaopay/09_inv/kakaopay_inv_06_chart`. **Opened.**
- Informs: S4
- Observed patterns:
  1. A full-width segmented control at the top, "일주일 | 1개월 | 3개월 | 6개월", with a white pill on gray for the selected item.
  2. Title "수익률" on the left and "▲ 1.04%" on the right (red triangle), with the date stamp "2021.02.10 기준" under it.
  3. The x-axis shows only its ends, "1개월 전" and "기준일". The gridlines are dashed with **no y-axis values**.
  4. A secondary metric row "설정 후 수익률 (?) ▲ 6.84%" has a help icon.
- Apply:
  - Period segmented control directly above the chart.
  - "기준" date under the headline number.
  - Relative endpoint labels ("7일 전" … "오늘").
  - A "?" icon that opens the data-info sheet.
- Don't apply: removing all y-axis values. Without them people can't read magnitude and screen readers have nothing to state. Keep at least min and max, or 3 ticks.

## G. 네이버페이 지출분석 (via wwit.design)

- URL: https://wwit.design/component/chart. Screenshot viewed: `npay/02_asset/02_expense/npay_expense_14_chart_tab`. **Opened.**
- Informs: S4, S1
- Observed patterns:
  1. Headline is **a sentence with the number highlighted**: "지난달 같은 기간보다 712,942원 덜 썼어요".
  2. Like-for-like comparison: the legend rows read "2월 13일까지 1,199,780원" and "1월 13일까지 1,912,722원". The chart marks the current day ("2.13"), with x labels only at the start, the marker and the end.
  3. Controls are stacked: top tabs "내역 | 지출분석", a month stepper "◀ 2월 ▶", and a segmented control "누적 | 주간 | 월간".
  4. A ranked list "…에 가장 많이 썼어요" shows rank badges 1–5, the name, the amount right-aligned and a chevron. Category rows show the amount with a signed change underneath ("-835,139원", "+281,790원").
- Apply:
  - An S4 headline sentence comparing equal windows ("지난 7일 게시물은 그 전 7일보다 42건 많아요"), only when both windows have data.
  - An S1 row with the value right-aligned and the change beneath it.
  - A "today" marker on the main chart.
- Don't apply:
  - Comparison sentences when the previous window is missing or partial. Show the one-line empty state instead.
  - A donut chart. Not needed in our screens.

## H. Bottom sheets: 네이버페이 보험료 추이 + 지그재그 가격 필터 (via wwit.design)

- URLs: https://wwit.design/component/bottomsheet and https://wwit.design/component/chart. Screenshots viewed: `npay_asset_37_bottomsheet_chart`, `zigzag_search_03_bottomsheet_chart`. **Opened.**
- Informs: S4 (data-info sheet), S3
- Observed patterns:
  1. NPay sheet: a centered title "내 보험료 추이" with an **explicit X close button** top-right; underline tabs "월별 | 종류별" inside the sheet; bars with direct value labels ("15만", "5만"); legend rows with values; a summary box "…또래보다 100,260원 많아요".
  2. Zigzag sheet: a grab handle; text tabs "가격 색상 카테고리 옵션"; a large range "1,000~80,000+" with an (i) icon; a footer with "가격 재설정" plus a primary CTA that **includes the result count**, "149,642개 상품보기".
- Apply:
  - A data-info sheet with a title, a visible close button and a grab handle.
  - In S3, filter or sort UI that states the resulting count ("음식 128개 보기").
- Don't apply:
  - Charts or tabs inside our data-info sheet. NN/g (R) says sheets are for brief supplementary content, so keep methodology as short text sections.

## I. Search, list and empty state: 리볼트 + 플랜핏 (via wwit.design)

- URL: https://wwit.design/pattern/search. Screenshots viewed: `revolt_search_08_empty`, `planfit_home_99_ex-list_01_search_filter`. **Opened.**
- Informs: S3, S1 (empty state)
- Observed patterns:
  1. 리볼트 shows one header row with a result count "0대" on the left and "최근 등록 순 ∨ | 필터" on the right; a green dot on the filter icon marks an active filter.
  2. 리볼트's empty result is **one question line plus one action**: "검색한 모델이 올라오면 알려드릴까요?" / "네, 알려주세요."
  3. 플랜핏 uses the placeholder "운동 이름으로 검색해보세요" and horizontal chips (♥, 가슴, 등, 하체).
  4. 플랜핏 shows a **section-level one-line empty state** inside the list: "즐겨찾기한 운동이 없습니다."
  5. 플랜핏 rows are a thumbnail, a bold name, a one-line descriptor and a heart.
- Apply:
  - An S3 header row: count + sort dropdown + filter, with an active-state dot.
  - The placeholder pattern "음식 이름으로 검색해보세요".
  - One-line empty states inside a section instead of a full-page illustration.
- Don't apply: a notify-me CTA. Only offer an action we actually support.

## J. wwit.design index and category pages

- URLs: https://wwit.design/, https://wwit.design/component/chart, https://wwit.design/component/bottomsheet, https://wwit.design/pattern/list — **opened**. No login; robots.txt is `Allow: /`.
- Informs: meta (source of E–I)
- Observed patterns:
  1. A Korean app archive organised by category (금융, 커머스 …), pattern (홈, 검색, 리스트 …) and component (입력, 탭, 바텀시트, 팝업, 차트).
  2. The chart category holds about 63 screens from 3o3, Alarmy, Banksalad, Heydealer, Hogangnono, KakaoPay, NPay, Pillyze, ShinhanPlay, Trost and Zigzag.
  3. Screens have no captions or alt text; only file names describe them.
  4. There is no 랭킹 category.
- Apply: use it for Korean-market screenshots. Cite the specific screen files (as in E–I), not the category page.
- Don't apply: anything inferred from file names alone. I only made claims about screens I actually viewed.

## K. Toss Design System (TDS Mobile): Tab, SegmentedControl, BottomSheet

- URLs:
  - https://tossmini-docs.toss.im/tds-mobile/components/tab/ — **opened**
  - https://tossmini-docs.toss.im/tds-mobile/components/segmented-control/ — **opened**
  - https://tossmini-docs.toss.im/tds-mobile/components/bottom-sheet/ — **opened**
- Informs: S4, S1, S3
- Observed patterns:
  1. Tab is for switching "여러 콘텐츠를 한 화면에서". It has `role="tablist"` / `role="tab"` and `aria-selected`; sizes large and small. Without `fluid`, "최대 4개의 아이템 사용을 권장해요". An icon-only tab needs an aria-label, and the docs say not to include the word "탭" in it.
  2. SegmentedControl picks one option, "Radio 컴포넌트와 같은 역할". It has `role="radiogroup"` / `role="radio"` and `aria-checked`. "fixed" is the default; "fluid" scrolls, and an arrow appears when the first item is hidden.
  3. BottomSheet has a Header (rendered as h1), a HeaderDescription, content and a CTA. Tapping the dim area and the back event both close it by default. Focus lock and screen-reader lock are on by default, with `ariaLabelledBy` / `ariaDescribedBy`. The header scrolls with content at 160%+ text size. It is meant for detail "페이지를 벗어나지 않고".
  4. The component list has a single chart component (Bar Chart) and no empty-state component.
- Apply:
  - **Tabs = content switch** for 관심 흐름 / 근거 (tablist semantics).
  - **Segmented control = parameter switch** for 7/30/90일 and source/metric (radiogroup semantics). Use the same split in S1 if a list toggle is ever needed.
  - Sheet accessibility defaults: focus lock, labelled by the title, back and dim tap close it.
- Don't apply: TDS React components themselves. We are vanilla JS, so replicate only the semantics.

## L. Apps in Toss: consumer UX guide

- URL: https://developers-apps-in-toss.toss.im/landing-page/landing-page-en/design/consumer-ux-guide — **opened**
- Informs: all, especially S4 sheet and empty states
- Observed patterns:
  1. All text uses 해요체 and active voice. Positive phrasing is preferred over "There isn't any".
  2. Never show a bottom sheet on entry that blocks the screen the user came for. Every prompt needs a clear way out. The dismiss button says "Close", not "Cancel".
  3. "Don't use an exclamation icon when nothing is wrong" and don't show a loading animation when the user doesn't need to wait.
  4. A tab bar uses 2–5 tabs.
- Apply:
  - 해요체 throughout.
  - The data-info sheet opens only on tap and has a "닫기" button.
  - Use a neutral icon, or none, for "데이터 부족" states. That is not an error.
- Don't apply: positive phrasing that hides absence. The empty state must still say plainly that data is missing, for example "비교할 이전 7일 데이터가 없어요".

## M. toss.tech: Toss's 8 UX writing principles

- URL: https://toss.tech/article/8-writing-principles-of-toss — **opened**
- Informs: all (copy)
- Observed patterns:
  1. Principles include "Weed cutting" ("의미 없는 단어를 모두 제거했는가?"), "Remove empty sentences", "Focus on key message" ("정말 중요한 메시지만 전달하고 있는가?"), "Easy to speak", "Suggest over force" and "Universal words".
  2. Core values: Clear 명확한, Concise 간결한, Casual 친근한, Respect 존중하는, Emotional 공감하는.
- Apply:
  - Rename jargon: "co-occurrence" becomes "함께 언급된 음식"; "중앙값" can stay but needs a one-line gloss in the sheet.
  - Keep empty states to one sentence.
  - No fear or FOMO copy ("놓치면 …").
- Don't apply: emotional tone on data statements. Numbers and states stay factual.

## N. tossfeed: why-securities-now

- URL: https://toss.im/tossfeed/article/why-securities-now — **opened**
- Informs: S4
- Observed patterns:
  1. The article praises the "흔한 ‘이동평균선’ 하나 없는 깨끗한 차트" as the difference from older MTS apps.
  2. The design goal is that users "꼭 알아야 할 정보를 쉽게 보고 직관적으로 이해". The team took apart jargon and dense report numbers.
- Apply: the main S4 chart has no overlays by default (no moving averages, no stacked series). One line, one metric, one source at a time.
- Don't apply: nothing to exclude, but the article gives no screen-level detail.

## O. CEO스코어데일리: 토스증권 '최근 주가 흐름' (secondary source)

- URL: https://www.ceoscoredaily.com/page/view/2026112515251083942 — **opened** (news article, not a screen)
- Informs: S4 evidence tab
- Observed patterns:
  1. The feature shows the past month's major price moves and their causes "시간순으로 정리해" (chronologically), with an AI summary.
  2. Signals are selected by an internal score built from article volume, topic novelty and correlation with price.
  3. Alerts show the % change with an analysed cause and open the detail screen.
- Apply: the evidence tab as a **chronological, dated list** of the posts and articles we actually collected, optionally anchored to dates on the main chart.
- Don't apply: AI-written cause summaries. We cannot verify causality, so use "같은 기간 언급" framing, never "원인". The article is company-sourced and the placement on screen isn't described.

## P. Apple HIG: Charts

- URLs: https://developer.apple.com/design/human-interface-guidelines/charts — the HTML rendered only a title. I opened the page's JSON source, https://developer.apple.com/tutorials/data/design/human-interface-guidelines/charts.json. **Opened (JSON).**
- Informs: S1 (sparkline labels), S2, S4
- Observed patterns:
  1. "Summarize the main message of your chart". Choose "a fixed or dynamic axis range depending on the meaning of your chart". Set the lower bound by mark type: bars can start at zero, but a zero baseline can hide differences in a line chart.
  2. "Prefer familiar sequences of values" for ticks (0, 5, 10). Use fewer gridlines and light labels when points can be inspected. In compact space, "maximize the width of the plot area".
  3. "Don't require interaction to reveal critical information". The Stocks app lets people "drag a vertical indicator". For small marks, expand the hit target to "the entire plot area".
  4. Accessibility labels should give actual values, not "rapidly" or "gradually"; write unambiguous dates ("June 6", not "6/6"); and "Describe what the chart's details represent".
  5. A small chart that opens a larger one gets one succinct label. "Avoid relying solely on color".
- Apply:
  - Sparkline aria-label with real numbers ("최근 7일 게시물 12건에서 30건").
  - Scrubbing across the full plot width on S4.
  - The headline and change readable without any tap.
  - Dates written as "12월 14일".
  - Line charts use a data-fit y-range; the S2 scatter count axes start at 0.
- Don't apply: Audio Graphs (an iOS API). On the web, substitute aria descriptions and a data table.

## Q. Apple HIG: Charting data

- URLs: https://developer.apple.com/design/human-interface-guidelines/charting-data (the HTML did not render) and its JSON https://developer.apple.com/tutorials/data/design/human-interface-guidelines/charting-data.json. **Opened (JSON).**
- Informs: S2, S3, S4
- Observed patterns:
  1. "Not every collection of data needs to be displayed in a chart". Consider "a list or table that people can scroll, search, and sort".
  2. "Prefer consistency across multiple charts". Keep "one chart type and consistent colors, annotations, layouts" when charts share data.
  3. Use a headline or summary ("Chance of light rain in the next hour"), but it "doesn't take the place of accessibility labels".
  4. "Keep a chart simple, letting people choose when they want additional details".
- Apply:
  - S3 is a list, not a chart.
  - S2's network gets a list alternative.
  - When switching source or metric on S4, keep chart type, layout and position identical and change only the series and labels.
- Don't apply: nothing specific to exclude.

## R. Nielsen Norman Group: Bottom sheets

- URL: https://www.nngroup.com/articles/bottom-sheet/ — **opened**
- Informs: S4
- Observed patterns:
  1. Provide a visible close button. A grab handle supplements it and doesn't replace it. Support system Back.
  2. Don't rely on swipe-down alone; swipe-only dismissal is inaccessible.
  3. Use sheets for quick or brief supplementary information, not "lengthy or complex content" and not "information users always need".
  4. Avoid stacking sheets on top of each other.
- Apply:
  - The data-info sheet has an X, Back closes it, and the methodology text stays short with anchors.
  - Critical caveats ("이 출처는 3일치만 있어요") are shown inline on the chart, not only in the sheet.
- Don't apply: nothing to exclude.

## S. Nielsen Norman Group: Empty states

- URL: https://www.nngroup.com/articles/empty-state-interface-design/ — **opened**
- Informs: S1, S3 (and every chart's no-data state)
- Observed patterns:
  1. "Totally empty states cause confusion about how and whether the system is working".
  2. The example message is "There are no records to display for the selected date range."
  3. Don't show "no records" while still loading; use a progress indicator.
  4. Use the empty state as a learning cue, with a direct pathway to the next task. Keep it brief.
- Apply:
  - Three distinct states: loading (skeleton), empty (one line plus the reason), and error (one line plus retry).
  - S1 example: "지금 뜨는 음식이 아직 없어요 · 비교할 이전 7일 데이터가 쌓이면 보여드려요."
- Don't apply: demo or sample data to fill an empty state. That violates our real-data-only rule.

## T. Datawrapper Academy: custom lines and areas in scatter plots

- URL: https://www.datawrapper.de/academy/scatterplots-add-custom-lines-and-areas — **opened**
- Informs: S2
- Observed patterns:
  1. `y = 50` draws a full-width horizontal line and `x = 2000` a vertical one; three or more points define an area.
  2. Styles include `@dashed` / `@dotted`, `@color`, `@opacity` (0–1) and `@width`.
  3. A line whose colour matches a symbol highlights with it on hover.
- Apply: the median guides on both axes as dashed, low-opacity lines, each labelled "중앙값 N건" / "중앙값 N개", so the quadrants read without extra boxes.
- Don't apply: shaded quadrant areas with labels like "기회 영역". That would be an interpretation we can't back with data.

## U. data.europa.eu: labelling scatter plots

- URL: https://data.europa.eu/apps/data-visualisation-guide/labelling-scatter-plots — **opened**
- Informs: S2
- Observed patterns:
  1. Label the points that matter, those with "very high or low values". It "might not be feasible to label every data point".
  2. Values can sit in the label or in tooltips shown on hover or click.
- Apply: on 360px, permanently label only the top few foods and outliers. Tap any dot for name and values, and mirror it in a list.
- Don't apply: hover-only tooltips. Touch needs tap, and the values must also exist as text.

## V. Neo4j: How to make graphs accessible

- URL: https://neo4j.com/blog/graph-database/how-to-make-graphs-accessible/ — **opened**
- Informs: S2 (network)
- Observed patterns:
  1. By default, give screen-reader users "a summary of what the graph contains".
  2. Screen readers impose a "linear, predefined order", and users can get "lost or trapped in the canvas".
  3. Where full accessibility isn't achievable, hide the canvas with aria-hidden and pair it with descriptions.
- Apply:
  - Mark the network canvas aria-hidden.
  - Add a one-line text summary ("떡볶이와 가장 자주 함께 언급된 음식은 …").
  - Add a focusable list of top pairs with counts.
- Don't apply: keyboard traversal of every node. Too heavy for a vanilla-JS student project; the list covers the same need.

## W. Orchard: exploring networks on mobile phones (Microsoft Research)

- URL: https://www.microsoft.com/en-us/research/?p=655770 — **opened** (abstract only)
- Informs: S2
- Observed patterns:
  1. Desktop-style coordinated views are impractical on phones.
  2. The authors propose "a new, list-based paradigm with gestural navigation".
  3. Users "could collect and combine these facets".
- Apply: on mobile, make the relation view **list-first**: pick a food, then see the foods mentioned with it and their counts. The node-link graph is a secondary visual.
- Don't apply: the faceted query language. It is out of scope.

## X. Pinterest Trends

- URLs:
  - https://trends.pinterest.com/ — **failed** (SPA; only the title "Pinterest Trends")
  - https://help.pinterest.com/en/business/article/pinterest-trends — **opened**
- Informs: S1, S4
- Observed patterns (from the help article only):
  1. Search trends show weekly, monthly and yearly change per trend.
  2. Graphs are normalised, with the peak "indexed to 100".
  3. Up to four keywords can be compared; history goes back up to two years.
  4. Audience trends "may not appear" if the audience is "not large enough yet", an explicit suppression threshold.
- Apply:
  - If any chart uses an index, say so in the axis label ("최고점=100").
  - Suppress when below a threshold, with a stated reason.
- Don't apply: comparing several keywords on one chart in S4. It conflicts with our one-series rule; compare in S2 instead.

## Y. TikTok Creative Center (Trends)

- URLs:
  - https://ads.tiktok.com/business/creativecenter/inspiration/popular/hashtag/pc/en — **failed**. It redirects to a "TikTok One" shell showing only the nav; the ranking is client-rendered or behind login.
  - https://ads.tiktok.com/help/article/how-to-use-trends?lang=en — **opened** (short)
- Informs: S1 (weak)
- Observed patterns:
  1. Trending hashtags can be filtered by industry and time frame.
  2. "See Analytics" opens a trendline, related videos, audience insights, regional popularity and related hashtags.
  3. The steps begin with logging in to Creative Center.
- Apply: a row tap leads to a detail page with a trendline, related items and evidence. This matches our S1 → S4 flow.
- Don't apply: Popular vs Breakout tabs and rank-change arrows. I did not see them, and third-party descriptions are unverified.

## Z. Robinhood: AAPL stock page

- URL: https://robinhood.com/us/en/stocks/AAPL/ — **partially** (text only; the chart and the daily change did not render)
- Informs: S4
- Observed patterns:
  1. Title "Apple", price $339.97, and a period selector "1D 1W 1M 3M YTD 1Y 5Y ALL".
  2. Sections "About", "Key Statistics", "News" and "Analyst ratings" are stacked headings, not tabs.
  3. Related lists carry a disclaimer that they are generated from Robinhood data and "are not recommendations".
- Apply: a short disclaimer on S2 relation lists, such as "함께 언급된 횟수 기준이며 추천이 아니에요".
- Don't apply: a long stacked-section page. We use two tabs instead.

## AA. Refero

- URLs:
  - https://refero.design/ and https://refero.design/apps/ios — **failed** (SPA, title only; screen library not visible)
  - https://refero.design/p/dashboard-ui-best-practices/ — **opened**
  - https://styles.refero.design/style/cd293b92-71a3-4cc2-a56b-0fa60425b42a ("Shares") — **opened** (low value)
- Informs: S1, S4 (weak)
- Observed patterns:
  1. The article says to limit the primary view to the "top three or four indicators" and to reduce complex charts to sparkline or summary views on small screens.
  2. It uses green for positive trends and red for declines.
  3. The Shares style shows a "Stats Display Block": a large figure with a "small percentage delta in muted green below".
- Apply: at most 1–3 headline figures on S4; sparklines only in S1 rows.
- Don't apply:
  - The green-up / red-down convention. Korean finance UIs I viewed use red ▲ for gains (KakaoPay F), and our brand is green, so green would read as "brand" rather than "up". Encode direction with sign, arrow and word, and use colour only as a secondary cue.
  - Desktop dashboard thumbnails. Not mobile evidence.

## AB. Mobbin

- URLs:
  - https://mobbin.com/explore/mobile/screens
  - https://mobbin.com/explore/mobile/screens/charts
  - https://mobbin.com/explore/mobile/screens/empty-state
  - https://mobbin.com/explore/mobile/screens/browse-discover
  - All **partially**: category listings and screen titles are visible; opening a screen leads to "Log in or join for free to continue browsing".
- Informs: none as evidence
- Observed (titles only): "Stock Details Chart" (Plata Card), "Daily Sleep Graph" (Ultrahuman), "Trending Deals Page", and Empty State examples incl. Evernote "No Results". The category list includes Charts, Graph UI, Dashboard, Empty State, Filter & Sort, Search and Leaderboard (336 screens).
- Apply / don't apply: not used. I did not see the screens, so no patterns are claimed.

## AC. Page Flows

- URL: https://pageflows.com/ — **partially** (landing only). The text says "Unlock full access to the Page Flows library with our affordable subscription plans" (3-day trial).
- Informs: none
- Apply / don't apply: not used. The flows are paywalled.

## AD. Dribbble

- URLs, all **failed**:
  - https://dribbble.com/search/trending-list-mobile-app
  - https://dribbble.com/tags/sparkline
  - https://dribbble.com/search/sparkline
  - https://dribbble.com/tags/ranking
  - WebFetch returned an empty page; curl got HTTP 202 with an empty body, which looks like a bot challenge.
- Informs: none. Not used, even for style.

## AE. toss.im home and 토스증권 web stock page

- URLs:
  - https://toss.im/ — **partially** (nav only: "서비스 / 비즈니스 / 회사소개 / 뉴스룸 / 채용", "앱 다운로드")
  - https://tossinvest.com/stocks/A005930/order — **failed** (only "지원하지 않는 브라우저예요" plus nav "홈 / 피드 / 주식 골라보기 / 내 계좌")
- Informs: none. The 토스증권 stock-detail chart itself was **not seen**; D, K, L, M and N are the Toss sources actually used.

## AF. Naver DataLab

- URL: https://datalab.naver.com/ — **blocked**. The fetch tool refused the domain, and robots.txt allows only `/` and `/index.naver` and disallows everything else. I did not try to work around it.
- Informs: none. 검색어트렌드 and 쇼핑인사이트 patterns were not observed.

---

## Coverage check

- **S1 유행 음식**: A, B, C, D, G, I, S, X, Y (+P for sparkline labels). That is 9+ opened.
- **S2 시장·연관 분석**: E (reference line), P, Q, T, U, V, W. That is 7 opened. Gap: no shipped consumer app screen with a scatter plot or co-occurrence network was viewable. Mobbin "Charts" was gated, so S2 rests on guidance docs plus one real reference-line example.
- **S3 전체 메뉴**: A, B, H, I, K, Q, S. That is 7 opened.
- **S4 음식 상세**: B, D, E, F, G, H, K, L, N, O, P, R, X (+Z partial). That is 13 opened.

## Synthesis: the most actionable patterns

1. **Two-line rank row (S1).**
   - Large rank numeral, then the bold food name, with "N건 · ▲ 변화" on the line below. Right-align the 7-day sparkline, and render it only when both windows are comparable.
   - Write the change as a sign or word and give it a screen-reader sentence ("3계단 상승").
   - Sources: D (실시간 차트), G (ranked list), C (단계 상승/하락), A (row graph aria-label).
2. **Keep "how big" and "how fast" as separately labelled fields.**
   - Never present a growth score as a %, and never show percentages on tiny bases. Show real counts.
   - Sources: A (volume vs %; the many identical 1,000% rows), B (Kingsbom +2,500% on under 100 searches).
3. **Rising vs sustained as status words derived from data,** for example "상승 중 / 유지 / 정점 지남", showing declines honestly. Sources: D (급등 vs 꾸준히), A (Active/Lasted), B (Exploding/Regular/Peaked, −71% peaked).
4. **Omit what isn't comparable, and say so in one line.**
   - Example: "비교할 이전 7일 데이터가 없어요".
   - Keep loading, empty and error visibly distinct.
   - Sources: C (no change at 01:00/08:00), X ("not large enough yet"), S, L.
5. **S4 headline = number + basis label + "기준" date,** plus an optional like-for-like sentence ("지난 7일은 그 전 7일보다 …"). Sources: E, F, G, D.
6. **One clean main chart; parameters by segmented control, content by tabs.**
   - Use a segmented control (radiogroup) for 7/30/90일 and source/metric, swapping series but never overlaying sources.
   - Use tabs (tablist) for 관심 흐름 / 근거.
   - No moving averages or extra overlays.
   - Sources: K, F, E, N, Q.
7. **Under every chart: source + freshness line, direct line labels, 3–4 familiar ticks,** with min/max always readable and a table/list fallback. Sources: E ("국토교통부에서 15분 전 확인"), P.
8. **Chart accessibility without interaction.**
   - The key value and the change are visible as text.
   - Scrub across the full plot width.
   - aria descriptions give real values and dates like "12월 14일", and nothing is colour-only.
   - Sources: P, Q; colour caution from AA and F.
9. **S2 relations, list-first.**
   - Scatter: dashed, low-opacity median lines labelled "중앙값 N"; label only top or outlier foods; tap for values.
   - Network: canvas aria-hidden plus a one-line summary plus a "함께 언급된 음식" list with counts and a "추천 아님" note.
   - Sources: T, U, E, W, V, Z.
10. **Data-info sheet and copy rules (S4, all).**
    - Sheet: title, visible "닫기", Back and dim tap close it, focus lock, short text only, no stacking, never auto-opened. Critical caveats stay inline.
    - Copy: 해요체, active voice, one sentence, jargon renamed ("함께 언급된").
    - Sources: R, K, L, M, H.
