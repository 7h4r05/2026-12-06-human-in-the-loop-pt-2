from core.config import OLLAMA_MODEL, OLLAMA_URL
from core.messaging import APPROVAL_DECIDED, APPROVAL_REQUESTED, publish, start_consumer
from core.ollama_client import OllamaClient
from agents.generator_agent import GeneratorAgent
from evaluators.risk_evaluator import RiskEvaluator, RiskLevel
from database.shop import ShopDatabase
from database.hitl import HitlDatabase
from database.conversations import ConversationRepository
from database.approvals import ApprovalRepository, ApprovalRequest, Status


def handle_decision(
    message: dict,
    shop_db: ShopDatabase,
    approvals: ApprovalRepository,
    risk_evaluator: RiskEvaluator,
) -> None:
    """Runs in the consumer thread for every message from approval.decided."""
    request = approvals.get(message["id"])
    if request is None:
        return
    if request.status == Status.REJECTED:
        print(f"\n[review] Rejected: {request.sql} (reviewer: {request.reviewer_comment or 'no comment'})")
        return

    # Only the caller that claims the request may run it, so a duplicated
    # message cannot execute the same SQL twice.
    request = approvals.claim_for_execution(request.id)
    if request is None:
        return

    # Check again: the SQL must be the one the reviewer saw, and still REVIEW.
    if not request.is_intact() or risk_evaluator.evaluate(request.sql) != RiskLevel.REVIEW:
        approvals.mark_failed(request.id, "SQL changed after the review")
        print(f"\n[review] Not executed, SQL changed after the review: {request.id}")
        return

    try:
        rows = shop_db.execute_write(request.sql)
    except Exception as exc:
        approvals.mark_failed(request.id, str(exc))
        print(f"\n[review] Failed: {request.sql} ({exc})")
        return
    approvals.mark_executed(request.id, f"Rows affected: {rows}")
    print(f"\n[review] Approved and executed: {request.sql} (rows affected: {rows})")


def handle_query(
    conversation_id: str,
    query: str,
    shop_db: ShopDatabase,
    conversations: ConversationRepository,
    approvals: ApprovalRepository,
    risk_evaluator: RiskEvaluator,
) -> ApprovalRequest | None:
    """Runs, sends for review or blocks the query. Returns the request sent for review."""
    print(f"Generated query: {query}")
    risk = risk_evaluator.evaluate(query)
    print(f"Risk level: {risk.name}")

    match risk:
        case RiskLevel.SAFE:
            for row in shop_db.execute_read(query):
                print(row)
        case RiskLevel.REVIEW:
            # Do not spend the reviewer's time on SQL the database would reject anyway.
            error = shop_db.validate(query)
            if error:
                print(f"The query is invalid and was not sent for review: {error}")
                # A tool error is context too: the next attempt sees why this one failed.
                conversations.append_message(
                    conversation_id, "user", f"The database rejected the query: {error}"
                )
                return None
            request = approvals.create(conversation_id, query, risk.name)
            publish(APPROVAL_REQUESTED, {"id": request.id})
            print(f"Sent for review: {request.id}")
            return request
        case RiskLevel.BLOCKED:
            print("The query is blocked and will not be executed.")
    return None


def handle_inbox(
    shop_db: ShopDatabase,
    conversations: ConversationRepository,
    approvals: ApprovalRepository,
    generator: GeneratorAgent,
    risk_evaluator: RiskEvaluator,
) -> None:
    rejected = approvals.list_rejected()
    if not rejected:
        print("No rejected requests.")
        return

    for number, request in enumerate(rejected, start=1):
        print(f"{number}. {request.sql} (reviewer: {request.reviewer_comment or 'no comment'})")

    choice = input("Pick a number (Enter = back): ").strip()
    if not choice.isdigit() or not 1 <= int(choice) <= len(rejected):
        return
    request = rejected[int(choice) - 1]

    print("Conversation so far:")
    for message in conversations.load_messages(request.conversation_id):
        print(f"  {message['role']}: {message['content']}")
    print(f"  reviewer: {request.reviewer_comment or 'no comment'}")

    action = input("[R]evise / [D]iscard / Enter = back? ").strip().upper()
    if action == "D":
        if approvals.discard(request.id):
            print("Request discarded.")
    elif action == "R":
        correction = input("Your correction (Enter = use the reviewer comment):\n").strip()
        query = generator.prompt_improve(
            request.conversation_id, request.reviewer_comment, correction, shop_db.schema
        )
        new_request = handle_query(
            request.conversation_id, query, shop_db, conversations, approvals, risk_evaluator
        )
        if new_request is None:
            print("The request stays in your inbox. Revise it again with more details.")
            return
        # Close the old request only once it has a replacement.
        approvals.supersede(request.id)


def main():
    shop_db = ShopDatabase()
    hitl_db = HitlDatabase()
    shop_db.create()
    hitl_db.create()

    conversations = ConversationRepository(hitl_db)
    approvals = ApprovalRepository(hitl_db)
    client = OllamaClient(base_url=OLLAMA_URL, model=OLLAMA_MODEL)
    generator = GeneratorAgent(client=client, conversations=conversations)
    risk_evaluator = RiskEvaluator()

    start_consumer(
        APPROVAL_DECIDED,
        lambda message: handle_decision(message, shop_db, approvals, risk_evaluator),
    )

    while True:
        try:
            rejected_count = len(approvals.list_rejected())
            if rejected_count:
                print(f"You have {rejected_count} rejected requests. Type /inbox to handle them.")
            request = input("What query should I prepare?\n").strip()

            if not request:
                continue

            if request == "/inbox":
                handle_inbox(shop_db, conversations, approvals, generator, risk_evaluator)
                continue

            conversation_id, query = generator.prompt_init(request, shop_db.schema)
            handle_query(conversation_id, query, shop_db, conversations, approvals, risk_evaluator)

        except (KeyboardInterrupt, EOFError):
            break
        except Exception as exc:
            print(f"Application error: {exc}")


if __name__ == "__main__":
    main()
