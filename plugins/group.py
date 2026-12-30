import html

from pyrogram import Client, filters
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from database import groups_col
from config import ADMINS


PAGE_SIZE = 8


# SAVE GROUP AUTOMATICALLY
@Client.on_message(filters.group, group=1)
async def save_group(client, message):

    chat = message.chat

    group_data = {
        "id": chat.id,
        "title": chat.title,
        "username": chat.username,
        "type": str(chat.type)
    }

    await groups_col.update_one(
        {"id": chat.id},
        {"$set": group_data},
        upsert=True
    )


# GROUP ID COMMAND
@Client.on_message(filters.command("id") & filters.group)
async def group_id(client, message):

    await message.reply_text(
        f"🆔 Group ID: `{message.chat.id}`"
    )


# SHOW REGISTERED GROUPS
async def show_groups(client, message, offset=0, edit=False):

    total = await groups_col.count_documents({})

    groups = await groups_col.find({}) \
        .sort("title", 1) \
        .skip(offset) \
        .limit(PAGE_SIZE) \
        .to_list(length=PAGE_SIZE)

    text = (
        "👥 <b>REGISTERED GROUPS</b>\n\n"
        f"📊 Total Groups: <code>{total}</code>\n"
        f"📄 Page: <code>{offset // PAGE_SIZE + 1}</code>\n\n"
    )

    for i, group in enumerate(groups, start=offset + 1):

        title = html.escape(
            group.get("title") or "Unknown"
        )

        chat_id = group.get("id", "N/A")
        username = group.get("username")

        text += f"<b>{i}. {title}</b>\n"
        text += f"🆔 <code>{chat_id}</code>\n"

        if username:
            text += f"🔗 @{html.escape(username)}\n"

        text += "\n"

    if not groups:
        text += "No registered groups found."

    buttons = []
    nav = []

    if offset > 0:
        nav.append(
            InlineKeyboardButton(
                "⬅️ Previous",
                callback_data=f"groups_page:{offset - PAGE_SIZE}"
            )
        )

    if offset + PAGE_SIZE < total:
        nav.append(
            InlineKeyboardButton(
                "Next ➡️",
                callback_data=f"groups_page:{offset + PAGE_SIZE}"
            )
        )

    if nav:
        buttons.append(nav)

    keyboard = (
        InlineKeyboardMarkup(buttons)
        if buttons else None
    )

    if edit:
        await message.edit_text(
            text,
            reply_markup=keyboard,
            parse_mode="html"
        )
    else:
        await message.reply_text(
            text,
            reply_markup=keyboard,
            parse_mode="html"
        )


# /GROUPS COMMAND - ADMINS ONLY
@Client.on_message(
    filters.command("groups") &
    filters.private &
    filters.user(ADMINS)
)
async def groups_command(client, message):

    await show_groups(client, message)


# NEXT / PREVIOUS BUTTONS
@Client.on_callback_query(
    filters.regex(r"^groups_page:(\d+)$")
)
async def groups_page_callback(client, query):

    if not query.from_user or query.from_user.id not in ADMINS:
        await query.answer(
            "Not Authorized!",
            show_alert=True
        )
        return

    offset = int(query.matches[0].group(1))

    await query.answer()

    await show_groups(
        client,
        query.message,
        offset=offset,
        edit=True
    )
