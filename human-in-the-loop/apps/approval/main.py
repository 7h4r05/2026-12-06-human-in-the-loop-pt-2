from core.messaging import APPROVAL_DECIDED, APPROVAL_REQUESTED, publish, start_consumer
from database.hitl import HitlDatabase
from database.conversations import ConversationRepository
from database.approvals import ApprovalRepository, ApprovalRequest


def notify(message: dict) -> None:
    """Runs in the consumer thread. Only notifies; the request is already in the database."""
    print(f"\n[review] New approval request: {message['id']}. Type /pending to review it.")


def review(
    request: ApprovalRequest,
    conversations: ConversationRepository,
    approvals: ApprovalRepository,
) -> None:
    print("Conversation:")
    for message in conversations.load_messages(request.conversation_id):
        print(f"  {message['role']}: {message['content']}")
    print(f"SQL to run: {request.sql}")
    print(f"Risk level: {request.risk}, expires at: {request.expires_at}")

    action = input("[A]ccept / [R]eject / Enter = back? ").strip().upper()
    if action == "A":
        decided = approvals.decide(request.id, approved=True)
    elif action == "R":
        comment = input("Comment for the author (optional):\n").strip()
        decided = approvals.decide(request.id, approved=False, comment=comment or None)
    else:
        return

    # decide() returns None when the request expired or was already decided.
    if decided is None:
        print("The request is no longer pending.")
        return
    publish(APPROVAL_DECIDED, {"id": decided.id})
    print(f"Decision sent: {decided.status}")


def handle_pending(conversations: ConversationRepository, approvals: ApprovalRepository) -> None:
    pending = approvals.list_pending()
    if not pending:
        print("No pending requests.")
        return

    for number, request in enumerate(pending, start=1):
        print(f"{number}. {request.sql} (risk: {request.risk})")

    choice = input("Pick a number (Enter = back): ").strip()
    if choice.isdigit() and 1 <= int(choice) <= len(pending):
        review(pending[int(choice) - 1], conversations, approvals)


def main():
    hitl_db = HitlDatabase()
    hitl_db.create()
    conversations = ConversationRepository(hitl_db)
    approvals = ApprovalRepository(hitl_db)

    start_consumer(APPROVAL_REQUESTED, notify)

    while True:
        try:
            # No decision means no execution: overdue requests are closed, never run.
            for request_id in approvals.expire_pending():
                print(f"Request expired: {request_id}")

            pending_count = len(approvals.list_pending())
            command = input(f"{pending_count} pending request(s). Type /pending to review them.\n").strip()
            if command == "/pending":
                handle_pending(conversations, approvals)

        except (KeyboardInterrupt, EOFError):
            break
        except Exception as exc:
            print(f"Application error: {exc}")


if __name__ == "__main__":
    main()
