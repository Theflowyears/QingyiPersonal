"""Parse browser, operating system, and device labels for visitor records."""
import re


def parse_client_ua(ua):
    """
    Human-readable interpretation of User-Agent.
    UA values are self-reported and can be spoofed.
    """

    ua = ua or ""

    low = ua.lower()


    client_type = "普通浏览器"
    client_icon = "👤"
    bot_name = ""
    bot_level = "normal"


    known_bots = [
        (
            "internetarchive",
            "Internet Archive"
        ),
        (
            "archive.org",
            "Internet Archive"
        ),
        (
            "googlebot",
            "Googlebot"
        ),
        (
            "bingbot",
            "Bingbot"
        ),
        (
            "baiduspider",
            "百度蜘蛛"
        ),
        (
            "yandexbot",
            "YandexBot"
        ),
        (
            "duckduckbot",
            "DuckDuckBot"
        ),
        (
            "facebookexternalhit",
            "Facebook Crawler"
        ),
        (
            "twitterbot",
            "Twitterbot"
        ),
        (
            "slurp",
            "Yahoo Slurp"
        ),
    ]


    for marker, name in known_bots:

        if marker in low:

            client_type = "自动化爬虫"
            client_icon = "🤖"
            bot_name = name
            bot_level = "bot"

            break


    if (
        "internetarchive-nod-thumbnailer"
        in low
    ):

        client_type = "自动化爬虫"

        client_icon = "🤖"

        bot_name = (
            "Internet Archive Thumbnailer"
        )

        bot_level = "bot"


    automation_markers = [
        "headlesschrome",
        "phantomjs",
        "selenium",
        "playwright",
        "puppeteer",
        "webdriver",
    ]


    if (
        bot_level == "normal"
        and
        any(
            x in low
            for x in automation_markers
        )
    ):

        client_type = "疑似自动化浏览器"

        client_icon = "⚙️"

        bot_name = (
            "Headless / Automation"
        )

        bot_level = "suspected"


    tool_markers = [
        (
            "curl/",
            "curl"
        ),
        (
            "wget/",
            "wget"
        ),
        (
            "python-requests",
            "Python Requests"
        ),
        (
            "python-httpx",
            "Python HTTPX"
        ),
        (
            "go-http-client",
            "Go HTTP Client"
        ),
    ]


    if bot_level == "normal":

        for marker, name in tool_markers:

            if marker in low:

                client_type = "程序化请求"

                client_icon = "⚙️"

                bot_name = name

                bot_level = "suspected"

                break


    # ------------------------------
    # Browser
    # ------------------------------

    browser = "未知"


    patterns = [
        (
            r'Edg/([\d.]+)',
            "Microsoft Edge"
        ),
        (
            r'OPR/([\d.]+)',
            "Opera"
        ),
        (
            r'Firefox/([\d.]+)',
            "Firefox"
        ),
        (
            r'Chrome/([\d.]+)',
            "Chrome"
        ),
        (
            r'Version/([\d.]+).*Safari/',
            "Safari"
        ),
    ]


    for pattern, name in patterns:

        m = re.search(
            pattern,
            ua,
            re.I
        )

        if m:

            browser = (
                f"{name} {m.group(1)}"
            )

            break


    # ------------------------------
    # OS
    # ------------------------------

    os_name = "未知"


    if "Windows NT 10.0" in ua:

        os_name = (
            "Windows NT 10.0"
        )


    elif "Windows NT 6.3" in ua:

        os_name = (
            "Windows 8.1"
        )


    elif "Windows NT 6.1" in ua:

        os_name = (
            "Windows 7"
        )


    else:

        mac = re.search(
            r'Mac OS X ([\d_]+)',
            ua
        )

        if mac:

            version = (
                mac.group(1)
                .replace(
                    "_",
                    "."
                )
            )

            os_name = (
                f"macOS {version}"
            )


        elif "Android" in ua:

            m = re.search(
                r'Android ([^;)\s]+)',
                ua
            )

            os_name = (
                "Android "
                +
                (
                    m.group(1)
                    if m
                    else ""
                )
            ).strip()


        elif (
            "iPhone" in ua
            or
            "iPad" in ua
        ):

            m = re.search(
                r'OS ([\d_]+)',
                ua
            )

            if m:

                version = (
                    m.group(1)
                    .replace(
                        "_",
                        "."
                    )
                )

                os_name = (
                    f"iOS/iPadOS {version}"
                )

            else:

                os_name = (
                    "iOS / iPadOS"
                )


        elif "Linux" in ua:

            os_name = "Linux"


    return {
        "client_type":
            client_type,

        "client_icon":
            client_icon,

        "bot_name":
            bot_name,

        "bot_level":
            bot_level,

        "browser_name":
            browser,

        "os_name":
            os_name,

        "is_bot":
            bot_level
            in (
                "bot",
                "suspected"
            )
    }
