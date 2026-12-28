import re
import asyncio

from html import escape
from urllib.parse import quote_plus
from datetime import datetime
from uuid import uuid4

from pyrogram import Client, filters, enums
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from database import (
    files_col,
    files_col2,
    files_col3,
    stats_col,
    search_sessions_col,
    missing_col
)

import imdbio

from tag_cleaner import clean_file_name

PAGE_SIZE = 8

# Prevent oversized user-generated MongoDB regular expressions.
MAX_SEARCH_QUERY_LENGTH = 80
MAX_SEARCH_WORDS = 10
MAX_SEARCH_WORD_LENGTH = 32

SEARCH_GROUP_LINK = "https://t.me/+Ik14BdOewjQzYjI1"

DATABASES = [
    (files_col, "1"),
    (files_col2, "2"),
    (files_col3, "3")
]


def normalize_title(value):
    value = re.sub(r"\.[^.]+$", "", (value or "")).casefold()
    return " ".join(
        re.findall(r"[^\W_]+", value, flags=re.UNICODE)
    )

def get_episode_number(filename):
    """Return (season, episode) for common TV episode filename formats."""
    if not filename:
        return None

    text = str(filename)
    patterns = [
        # S01E02, S01 EP02, S01-E02, S1_EP2
        r"\bS(\d{1,2})[ ._-]*E(?:P)?[ ._-]*(\d{1,3})\b",
        # 1x02
        r"\b(\d{1,2})x(\d{1,3})\b",
        # Season 1 Episode 02 / Season 1 - Ep 02
        r"\bSeason[ ._-]*(\d{1,2})[ ._-]*(?:Episode|Ep)[ ._-]*(\d{1,3})\b",
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return int(match.group(1)), int(match.group(2))

    return None


def get_language_priority(filename):
    """Detect language from filename."""

    if not filename:
        return 99

    text = str(filename).casefold()

    languages = [
        ["malayalam", "mal"],
        ["tamil", "tam"],
        ["english", "eng"],
        ["hindi", "hin"],
        ["telugu", "tel"],
        ["kannada", "kan"],
        ["bengali", "bangla", "ben"],
        ["marathi", "mar"],
        ["punjabi", "panjabi", "pan"],
        ["gujarati", "guj"],
        ["arabic", "ara"],
        ["japanese", "jpn"],
        ["korean", "kor"],
        ["chinese", "chi", "zho"],
        ["spanish", "spa"],
        ["french", "fre", "fra"],
        ["german", "ger", "deu"],
        ["russian", "rus"],
    ]

    for priority, aliases in enumerate(languages):
        for alias in aliases:
            if re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", text):
                return priority

    return 99

def build_search_filter(query):
    """Build a bounded, punctuation-tolerant MongoDB search filter."""
    query = (query or "").strip()

    if not query or len(query) > MAX_SEARCH_QUERY_LENGTH:
        return None

    groups = query.split()
    if not groups or len(groups) > MAX_SEARCH_WORDS:
        return None

    word_patterns = []

    for group in groups:
        word = re.sub(r"[^\w]", "", group, flags=re.UNICODE)

        if not word:
            continue

        if len(word) > MAX_SEARCH_WORD_LENGTH:
            return None

        pattern = r"[\W_]*".join(re.escape(char) for char in word)
        word_patterns.append(pattern)

    if not word_patterns:
        return None

    if len(word_patterns) == 1:
        pattern = r"(^|[\W_])" + word_patterns[0] + r"($|[\W_])"
    else:
        pattern = (
            r"(^|[\W_])"
            + r"[\W_]+".join(word_patterns)
            + r"($|[\W_])"
        )

    if len(pattern) > 2048:
        return None

    base_filter = {
        "$or": [
            {
                "file_name": {
                    "$regex": pattern,
                    "$options": "i"
                }
            },
            {
                "$and": [
                    {
                        "$or": [
                            {"file_name": {"$exists": False}},
                            {"file_name": None},
                            {"file_name": ""}
                        ]
                    },
                    {
                        "caption": {
                            "$regex": pattern,
                            "$options": "i"
                        }
                    }
                ]
            }
        ]
    }

    # Language search support
    language_aliases = {
        "malayalam", "mal",
        "tamil", "tam",
        "english", "eng",
        "hindi", "hin",
        "telugu", "tel",
        "kannada", "kan",
        "bengali", "bangla", "ben",
        "marathi", "mar",
        "punjabi", "panjabi", "pan",
        "gujarati", "guj",
        "arabic", "ara",
        "japanese", "jpn",
        "korean", "kor",
        "chinese", "chi", "zho",
        "spanish", "spa",
        "french", "fre", "fra",
        "german", "ger", "deu",
        "russian", "rus"
    }

    if len(groups) > 1 and groups[-1].casefold() in language_aliases:
        title_only_filter = build_search_filter(
            " ".join(groups[:-1])
        )

        if title_only_filter:
            return {
                "$or": [
                    base_filter,
                    title_only_filter
                ]
            }

    return base_filter


def get_file_buttons(
    client,
    results,
    session_id,
    page,
    total_pages
):

    buttons = []

    for file, db_number in results:

        original_name = (
            file.get("file_name")
            or file.get("caption")
            or "Unknown File"
        )

        file_name = clean_file_name(original_name)
        file_size = file.get("file_size", 0) or 0

        if file_size >= 1024 ** 3:
            size_text = f"{file_size / (1024 ** 3):.1f} GB"
        elif file_size >= 1024 ** 2:
            size_text = f"{file_size / (1024 ** 2):.1f} MB"
        else:
            size_text = f"{file_size / 1024:.0f} KB"

        document_id = str(file["_id"])
        payload = f"f{db_number}_{document_id}"

        buttons.append([
            InlineKeyboardButton(
                text=f"📄 {size_text} · {file_name[:45]}",
                url=f"https://t.me/{client.me.username}?start={payload}"
            )
        ])

    navigation = []

    if page > 0:
        navigation.append(
            InlineKeyboardButton(
                "⬅️ Previous",
                callback_data=f"pg:{session_id}:{page - 1}"
            )
        )

    if page < total_pages - 1:
        navigation.append(
            InlineKeyboardButton(
                "Next ➡️",
                callback_data=f"pg:{session_id}:{page + 1}"
            )
        )

    if navigation:
        buttons.append(navigation)

    return InlineKeyboardMarkup(buttons)

async def get_search_results(search_filter, query, page=0):

    query = query.strip()
    page = max(0, int(page))
    limit = (page + 1) * PAGE_SIZE

    normalized_query = normalize_title(query)
    normalized_tokens = normalized_query.split()

    prefix_pattern = (
        r"(^|[\W_])"
        + r"[\W_]+".join(
            r"[\W_]*".join(re.escape(char) for char in token)
            for token in normalized_tokens
        )
        + r"($|[\W_])"
    )

    name_expression = {
        "$cond": [
            {
                "$ne": [
                    {"$ifNull": ["$file_name", ""]},
                    ""
                ]
            },
            "$file_name",
            "$caption"
        ]
    }

    async def fetch_database(collection, db_number):

        if collection is None:
            return []

        pipeline = [
            {"$match": search_filter},
            {
                "$addFields": {
                    "_search_priority": {
                        "$cond": [
                            {
                                "$regexMatch": {
                                    "input": {
                                        "$ifNull": [
                                            name_expression,
                                            ""
                                        ]
                                    },
                                    "regex": prefix_pattern,
                                    "options": "i"
                                }
                            },
                            0,
                            1
                        ]
                    }
                }
            },
            {
                "$project": {
                    "_search_priority": 0
                }
            }
        ]

        results = await collection.aggregate(
            pipeline
        ).to_list(length=None)

        return [
            (file, db_number)
            for file in results
        ]

    tasks = [
        fetch_database(collection, db_number)
        for collection, db_number in DATABASES
    ]

    database_results = await asyncio.gather(*tasks)

    all_results = [
        item
        for results in database_results
        for item in results
    ]


    query_normalized = normalize_title(query)


    def sort_key(item):

        file = item[0]

        file_name = (
            file.get("file_name")
            or file.get("caption")
            or ""
        ).strip()

        name = normalize_title(file_name)

        if name == query_normalized:
            priority = 0

        elif (
            len(query_normalized.split()) == 1
            and re.match(
                r"^" + re.escape(query_normalized)
                + r"\s+(?:19|20)\d{2}\b",
                name
            )
        ):
            priority = 0

        elif name.startswith(query_normalized + " "):
            priority = 1

        else:
            priority = 2

        language_priority = get_language_priority(file_name)

        episode = get_episode_number(file_name)

        file_date = file.get("date")
        try:
            date_value = file_date.timestamp() if file_date else 0
        except (AttributeError, ValueError, OSError):
            date_value = 0

        if episode is not None:
            season, episode_number = episode
            return (
                priority,
                language_priority,
                0,
                season,
                episode_number,
                -date_value
            )

        return (
            priority,
            language_priority,
            1,
            0,
            0,
            -date_value
        )

    all_results.sort(key=sort_key)



    start = page * PAGE_SIZE
    end = start + PAGE_SIZE

    return all_results[start:end]


async def count_search_results(search_filter):

    async def count_database(collection):

        if collection is None:
            return 0

        return await collection.count_documents(search_filter)

    tasks = [
        count_database(collection)
        for collection, db_number in DATABASES
    ]

    counts = await asyncio.gather(*tasks)

    return sum(counts)

async def get_search_metadata(search_filter):

    languages = set()
    qualities = set()

    language_list = {
        "Malayalam": ["mal", "malayalam"],
        "Tamil": ["tam", "tamil"],
        "English": ["eng", "english"],
        "Hindi": ["hin", "hindi"],
        "Telugu": ["tel", "telugu"],
        "Kannada": ["kan", "kannada"]
    }

    quality_list = [
        "HD_Original",
        "2160p",
        "1080p",
        "720p",
        "480p",
        "BluRay",
        "WEB-DL",
        "HDRip"
    ]

    async def fetch_files(collection):
        if collection is None:
            return []

        return await collection.find(
            search_filter,
            {"file_name": 1, "caption": 1}
        ).to_list(length=None)

    results = await asyncio.gather(
        *[fetch_files(collection) for collection, _ in DATABASES]
    )

    for files in results:
        for file in files:
            name = str(
                file.get("file_name")
                or file.get("caption")
                or ""
            )

            for language, aliases in language_list.items():
                if any(
                    re.search(
                        rf"(?<![a-z]){re.escape(alias)}(?![a-z])",
                        name,
                        re.I
                    )
                    for alias in aliases
                ):
                    languages.add(language)

            for quality in quality_list:
                if re.search(
                    re.escape(quality).replace(r"\_", r"[_ .-]?"),
                    name,
                    re.I
                ):
                    qualities.add(quality)

    language_text = ", ".join(
        lang for lang in language_list if lang in languages
    ) or "Unknown"

    quality_text = ", ".join(
        q for q in quality_list if q in qualities
    ) or "Unknown"

    return language_text, quality_text


async def show_page(
    client,
    message,
    query,
    session_id,
    page
):

    search_filter = build_search_filter(query)

    if not search_filter:
        if len(query) > MAX_SEARCH_QUERY_LENGTH:
            await message.reply_text(
                f"Search is too long. Please keep it under {MAX_SEARCH_QUERY_LENGTH} characters."
            )
        return

    total = await count_search_results(search_filter)

    total_pages = max(
        1,
        (total + PAGE_SIZE - 1) // PAGE_SIZE
    )

    page = max(0, min(page, total_pages - 1))

    results = await get_search_results(
        search_filter,
        query,
        page
    )

    keyboard = get_file_buttons(
        client,
        results,
        session_id,
        page,
        total_pages
    )
    
    languages, quality = await get_search_metadata(
        search_filter
    )

    await message.edit_text(
        f"»  ꜰɪʟᴍ : {query}\n"
        f"»  ʟᴀɴɢᴜᴀɢᴇ : {languages}\n"
        f"»  ǫᴜᴀʟɪᴛʏ : {quality}\n"
        f"»  ᴛᴏᴛᴀʟ ꜰɪʟᴇꜱ : {total}\n\n"
        f"【 📄 ᴘᴀɢᴇ : {page + 1:02d} / {total_pages:02d} 】\n\n"
        f"⟬ ᴛᴇᴀᴍ ғʟɪᴍ ᴍᴀxx ⟭",
        reply_markup=keyboard
    )


async def get_movie_suggestions(query, bulk=False):
    if not query or not query.strip():
        return None

    try:
        import os
        import json
        import urllib.request
        from difflib import SequenceMatcher
        from types import SimpleNamespace

        api_key = os.getenv("OMDB_API_KEY")
        if not api_key:
            print("OMDb API Key missing")
            return None

        query = query.strip()
        search_terms = [query]

        # Try shorter prefixes for spelling mistakes
        if len(query) >= 4:
            search_terms.append(query[:4])
        if len(query) >= 3:
            search_terms.append(query[:3])

        found = {}

        def fetch_movies(term):
            url = (
                "https://www.omdbapi.com/"
                f"?apikey={api_key}"
                f"&s={quote_plus(term)}"
                "&type=movie&page=1"
            )

            request = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0"}
            )

            with urllib.request.urlopen(
                request, timeout=15
            ) as response:
                return json.loads(
                    response.read().decode("utf-8")
                )

        for term in search_terms:
            try:
                result = await asyncio.to_thread(
                    fetch_movies, term
                )

                if result.get("Response") == "True":
                    for item in result.get("Search", []):
                        title = item.get("Title")
                        year = item.get("Year")

                        if title:
                            found[title.casefold()] = (
                                title, year
                            )

            except Exception as e:
                print(f"OMDb Search Error ({term}): {e}")

        if not found:
            return None

        ranked = []

        for title, year in found.values():
            score = SequenceMatcher(
                None,
                query.casefold(),
                title.casefold()
            ).ratio()

            if (
                query.casefold() in title.casefold()
                or score >= 0.40
            ):
                ranked.append((
                    score,
                    SimpleNamespace(
                        title=title,
                        year=year
                    )
                ))

        ranked.sort(
            key=lambda item: item[0],
            reverse=True
        )

        results = [item[1] for item in ranked[:6]]

        if not results:
            return None

        return results if bulk else results[0]

    except Exception as e:
        print(f"OMDb Search Error: {e}")
        return None

async def advantage_spell_chok(client, msg):

    mv_rqst = msg.text or ""

    if not mv_rqst.strip():
        return

    cleaned_query = re.sub(
        r"\b(pl(i|e)\*?(s|z+|ease|se|ese|(e+)s(e)?)|"
        r"((send|snd|giv(e)?|gib)(\sme)?)|movie(s)?|new|latest|"
        r"br((o|u)h?)\*|mal(ayalam)?|t(h)?amil|file|that|find|"
        r"full\smovie|any(one)|with\ssubtitle(s)?)",
        "",
        mv_rqst,
        flags=re.IGNORECASE
    ).strip()

    if not cleaned_query:
        cleaned_query = mv_rqst.strip()

    reqst_gle = quote_plus(mv_rqst)

    google_button = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "🔎 ᴄʜᴇᴄᴋ sᴘᴇʟʟ (ɢᴏᴏɢʟᴇ) 🔎",
                url=f"https://www.google.com/search?q={reqst_gle}"
            )
        ]
    ])

    try:
        movies = await get_movie_suggestions(
            cleaned_query,
            bulk=True
        )
    except Exception as e:
        print(f"IMDbIO Error: {e}")
        movies = None

    movielist = []
    seen = set()

    if movies:

        for movie in movies[:6]:

            title = getattr(movie, "title", None)
            year = getattr(movie, "year", None)

            if not title:
                continue

            title = str(title).strip()

            year_match = re.search(
                r"\b(19\d{2}|20\d{2})\b",
                str(year)
            ) if year else None

            year_text = (
                f" {year_match.group(1)}"
                if year_match else ""
            )

            movie_name = f"{title}{year_text}"

            if movie_name.casefold() not in seen:
                seen.add(movie_name.casefold())
                movielist.append(movie_name)

            if len(movielist) >= 6:
                break

    text = ""
    
    if movielist:


        for index, movie_name in enumerate(movielist, start=1):
            text += (
                f"<b>{index}.</b> "
                f"<code>{escape(movie_name)}</code>\n"
            )

    else:

        text += (
            "\n\n<blockquote>"
            "<b>ɴᴏᴛʜɪɴɢ ғᴏᴜɴᴅ ⚠️</b>\n\n"
            "<b>ᴄʜᴇᴄᴋ ᴛʜᴇ sᴘᴇʟʟɪɴɢ ᴀɴᴅ ᴛʀʏ ᴀɢᴀɪɴ.</b>\n\n"
            "<b>സിനിമയുടെ പേര് ശരിയാണോ എന്ന് നോക്കൂ "
            "അതിനുശേഷം വീണ്ടും സെർച്ച് ചെയ്യുക.</b>\n\n"
            "<b>ᴏᴛᴛ റിലീസ് ആവാത്ത സിനിമകൾ ചോദിക്കരുത്.\n\n"
            "ᴛʜᴇᴀᴛʀᴇ ᴘʀɪɴᴛ ഇവിടെ ലഭിക്കില്ല.</b>"
            "</blockquote>"
        )

    await msg.reply_text(
        text=text,
        reply_markup=google_button,
        reply_to_message_id=msg.id,
        parse_mode=enums.ParseMode.HTML,
        disable_web_page_preview=True
    )


@Client.on_message(
    filters.group & filters.text
)
async def auto_filter(client, message):

    query = message.text.strip()

    if query.startswith("/") or len(query) < 2:
        return

    search_filter = build_search_filter(query)

    if not search_filter:
        return

    total = await count_search_results(search_filter)

    if not total:

        query_key = re.sub(
            r"[^\w]+",
            " ",
            query.casefold()
        ).strip()

        if query_key:

            await missing_col.update_one(
                {"normalized_name": query_key},
                {
                    "$setOnInsert": {
                        "movie_name": query
                    }
                },
                upsert=True
            )

        try:
            await advantage_spell_chok(client, message)
        except Exception as e:
            print(f"Spelling Check Error: {e}")

        return

    await stats_col.update_one(
        {"_id": "bot_stats"},
        {"$inc": {"searches": 1}},
        upsert=True
    )

    session_id = uuid4().hex

    await search_sessions_col.insert_one({
        "_id": session_id,
        "query": query,
        "chat_id": message.chat.id,
        "created_at": datetime.utcnow()
    })

    total_pages = max(
        1,
        (total + PAGE_SIZE - 1) // PAGE_SIZE
    )

    results = await get_search_results(
        search_filter,
        query
    )

    keyboard = get_file_buttons(
        client,
        results[:PAGE_SIZE],
        session_id,
        0,
        total_pages
    )


    languages, quality = await get_search_metadata(
        search_filter
    )

    await message.reply_text(
        f"»  ꜰɪʟᴍ : {query}\n"
        f"»  ʟᴀɴɢᴜᴀɢᴇ : {languages}\n"
        f"»  ǫᴜᴀʟɪᴛʏ : {quality}\n"
        f"»  ᴛᴏᴛᴀʟ ꜰɪʟᴇꜱ : {total}\n\n"
        f"【 📄 ᴘᴀɢᴇ : 01 / {total_pages:02d} 】\n\n"
        f"⟬ ᴛᴇᴀᴍ ғʟɪᴍ ᴍᴀxx ⟭",
        reply_markup=keyboard
    )


@Client.on_callback_query(
    filters.regex(r"^pg:")
)
async def pagination_callback(client, callback_query):

    try:
        _, session_id, page = callback_query.data.split(":")
        page = int(page)

    except (ValueError, AttributeError):

        await callback_query.answer(
            "Invalid Page!",
            show_alert=True
        )
        return

    session = await search_sessions_col.find_one({
        "_id": session_id
    })

    if not session:

        await callback_query.answer(
            "⌛ Pagination expired! Please search again.",
            show_alert=True
        )
        return

    if callback_query.message.chat.id != session["chat_id"]:

        await callback_query.answer(
            "Invalid Session!",
            show_alert=True
        )
        return

    await callback_query.answer()

    await show_page(
        client,
        callback_query.message,
        session["query"],
        session_id,
        page
    )


@Client.on_callback_query(
    filters.regex(r"^searchnow:")
)
async def search_now_callback(client, callback_query):

    await callback_query.answer(
        "🔎 Open the group and search your movie!",
        url=SEARCH_GROUP_LINK
    )
