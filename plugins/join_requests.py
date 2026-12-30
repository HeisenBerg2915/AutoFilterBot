from pyrogram import Client
from pyrogram.types import ChatJoinRequest, ChatMemberUpdated
from pyrogram.enums import ChatMemberStatus

from database import reqone, reqtwo


# CHANNEL IDs
CHANNEL_1_ID = -1003907608959
CHANNEL_2_ID = -1002670818803


@Client.on_chat_join_request()
async def track_join_request(client, request: ChatJoinRequest):

    user_id = request.from_user.id
    chat_id = request.chat.id

    print("========== JOIN REQUEST DEBUG ==========")
    print("USER ID:", user_id)
    print("CHAT ID:", chat_id)
    print("========================================")

    try:

        # CHANNEL 1 REQUEST
        if chat_id == CHANNEL_1_ID:

            await reqone.update_one(
                {"user_id": user_id},
                {
                    "$set": {
                        "user_id": user_id,
                        "channel_id": chat_id
                    }
                },
                upsert=True
            )

            print(f"✅ CHANNEL 1 REQUEST SAVED: {user_id}")

        # CHANNEL 2 REQUEST
        elif chat_id == CHANNEL_2_ID:

            await reqtwo.update_one(
                {"user_id": user_id},
                {
                    "$set": {
                        "user_id": user_id,
                        "channel_id": chat_id
                    }
                },
                upsert=True
            )

            print(f"✅ CHANNEL 2 REQUEST SAVED: {user_id}")

        else:

            print(f"⚠️ UNKNOWN CHANNEL ID: {chat_id}")

    except Exception as e:

        print(
            f"❌ JOIN REQUEST ERROR: {type(e).__name__}: {e}"
        )


@Client.on_chat_member_updated()
async def track_member_leave(client, update: ChatMemberUpdated):

    chat_id = update.chat.id
    user_id = update.new_chat_member.user.id
    status = update.new_chat_member.status

    if status not in (
        ChatMemberStatus.LEFT,
        ChatMemberStatus.BANNED
    ):
        return

    try:
        if chat_id == CHANNEL_1_ID:
            await reqone.delete_one({
                "user_id": user_id
            })
            print(f"CHANNEL 1 RECORD REMOVED: {user_id}")

        elif chat_id == CHANNEL_2_ID:
            await reqtwo.delete_one({
                "user_id": user_id
            })
            print(f"CHANNEL 2 RECORD REMOVED: {user_id}")

    except Exception as e:
        print(f"MEMBER LEAVE ERROR: {e}")

