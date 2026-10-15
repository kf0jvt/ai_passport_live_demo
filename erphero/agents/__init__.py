def load_agents() -> None:
    """Import the MVP agents and register them with the run framework."""
    from erphero.agents import base
    from erphero.agents.invoice_approve import run_invoice_approve_agent
    from erphero.agents.invoice_match import run_invoice_match_agent
    from erphero.agents.payment_release import run_payment_release_agent

    base.register("invoice.match.agent", "invoice", run_invoice_match_agent)
    base.register("invoice.approve.agent", "invoice", run_invoice_approve_agent)
    base.register("payment.release.agent", "invoice", run_payment_release_agent)
