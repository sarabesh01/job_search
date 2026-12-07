from datetime import datetime
import json, re, string, time
from playwright.sync_api import sync_playwright

today = datetime.now().strftime("%Y-%m-%d")
Output_List = []

CONCURRENT_TABS = 10  # same as your concurrent_requests


def clean(data):
    data = str(data)
    data = re.sub(r'\s\s+', ' ', data)
    data = re.sub(r'\n|\\n|\r|\\r', ' ', data)
    data = re.sub(r'\t|\\t', ' ', data)
    data = re.sub(r'<[^>]*?>', ' ', data)
    data = re.sub(r'\s\s+', ' ', data)
    data = re.sub(r'\s*\,\s*$', '', data)
    data = re.sub(r'\s*\.\s*$', '', data)
    data = re.sub(r'\s*$', '', data)
    data = re.sub(r'^\s*', '', data)
    data = re.sub(r'^\s*\|\s*', '', data)
    data = re.sub(r'\s*\|\s*$', '', data)
    data = re.sub(r'\&amp\;', '&', data)
    data = re.sub(r'None', '', data)
    data = re.sub(r'^\s*\:\s*', '', data)
    data = re.sub(r'\s*\:\s*$', '', data)
    data = re.sub(r'\s*\&nbsp;\s*', '', data)
    if isinstance(data, str):
        data = re.sub(f"[^{re.escape(string.printable)}]", "", data)
    return data


def _parse_jobs_from_json(json_con):
    if 'jobDetails' not in json_con:
        return 0
    for job_blk in json_con['jobDetails']:
        name = posted_time = companyName = skills = jobDescription = experience = currency = salary = location_val = detail_link = ''
        name           = job_blk.get('title', '')
        posted_time    = job_blk.get('footerPlaceholderLabel', '')
        companyName    = job_blk.get('companyName', '')
        skills         = job_blk.get('tagsAndSkills', '')
        jobDescription = job_blk.get('jobDescription', '')
        experience     = job_blk.get('experienceText', '')
        currency       = job_blk.get('currency', '')
        detail_link    = "https://www.naukri.com" + job_blk['jdURL'] if 'jdURL' in job_blk else ''
        for ph in job_blk.get('placeholders', []):
            if experience == '' and ph['type'] == 'experience':
                experience = ph['label']
            if ph['type'] == 'salary':
                salary = ph['label']
            if ph['type'] == 'location':
                location_val = ph['label']
        Output_List.append({
            "SL NO.":       None,
            "DATE":         today,
            "NAME":         clean(name),
            "DETAIL LINK":  detail_link,
            "COMPANY NAME": clean(companyName),
            "LOCATION":     clean(location_val),
            "SKILLS":       clean(skills),
            "SALARY":       clean(salary),
            "EXPERIENCE":   clean(experience),
            "POSTED TIME":  clean(posted_time),
            "CURRENCY":     clean(currency),
            "DESCRIPTION":  clean(jobDescription),
        })
    return len(json_con['jobDetails'])


def scrape(info):
    Output_List.clear()  # reset per role so results don't leak between roles
    try:
        keyword_slug  = info['job_title_keyword'].replace(' ', '-')
        keyword_param = info['job_title_keyword'].replace(' ', '+')
        location      = info['job_location']

        def make_url(page_no):
            suffix = "" if page_no == 1 else f"-{page_no}"
            return (
                f"https://www.naukri.com/{keyword_slug.lower()}-jobs-in-{location}{suffix}"
                f"?jobAge=2"
            )

        with sync_playwright() as p:

            # ── Use real Chrome with persistent profile (no cookie management needed) ──
            context = p.chromium.launch_persistent_context(
                user_data_dir="chrome_profile",
                channel="chrome",
                headless=False,
                args=["--disable-blink-features=AutomationControlled"],
                viewport={"width": 1366, "height": 768},
            )

            # ── Page 1: get total count ──
            home_json = {"value": None}
            tab = context.new_page()

            def capture_home(response):
                if "jobapi/v3/search" in response.url:
                    try:
                        home_json["value"] = response.json()
                    except:
                        pass

            tab.on("response", capture_home)
            tab.goto(make_url(1), wait_until="domcontentloaded", timeout=30000)
            tab.wait_for_timeout(3000)
            tab.close()

            if not home_json["value"] or 'noOfJobs' not in home_json["value"]:
                print("[!] Could not get job count, stopping.")
                context.close()
                return

            total_jobs  = home_json["value"]['noOfJobs']
            total_pages = round(total_jobs / 20)
            print(f"[+] Total jobs: {total_jobs} | Pages: {total_pages}")

            count = _parse_jobs_from_json(home_json["value"])
            print(f"[+] Page 1: {count} jobs")

            time.sleep(2)

            # ── Pages 2-N: open in parallel batches (your Selenium logic) ──
            page_nums = list(range(2, total_pages + 1))

            for i in range(0, len(page_nums), CONCURRENT_TABS):
                batch = page_nums[i: i + CONCURRENT_TABS]
                print(f"[*] Batch pages: {batch}")

                # ── Open all tabs in batch (like your window.open loop) ──
                tab_data = {}
                for pg_no in batch:
                    tab = context.new_page()
                    api_data = {"value": None}

                    def make_capture(store):
                        def capture(response):
                            if "jobapi/v3/search" in response.url:
                                try:
                                    store["value"] = response.json()
                                except:
                                    pass
                        return capture

                    tab.on("response", make_capture(api_data))
                    tab.goto(make_url(pg_no), wait_until="domcontentloaded", timeout=30000)
                    tab_data[pg_no] = (tab, api_data)

                # ── Read all tabs — wait until API response found, not fixed timeout ──
                for pg_no, (tab, api_data) in tab_data.items():
                    try:
                        # Wait until api_data is populated (check every 200ms, max 15s)
                        for _ in range(75):
                            if api_data["value"] is not None:
                                break
                            tab.wait_for_timeout(200)

                        json_con = api_data["value"]
                        if not json_con:
                            print(f"[!] Page {pg_no}: No API response captured")
                        else:
                            count = _parse_jobs_from_json(json_con)
                            print(f"[+] Page {pg_no}: {count} jobs")
                    except Exception as e:
                        print(f"[!] Page {pg_no} error: {e}")
                    finally:
                        tab.close()

                time.sleep(1)

            context.close()

        for i, row in enumerate(Output_List, start=1):
            row["SL NO."] = i

        print(f"\n[+] Total scraped: {len(Output_List)}")

    except Exception as e:
        print(f"Error in scrape function: {e}")