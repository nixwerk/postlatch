import asyncio

from postlatch.terminal.effects import Effect, EffectRunner, safe_exception_message


def test_mailbox_mutations_and_session_operations_are_serialized() -> None:
    async def scenario() -> None:
        started = asyncio.Event()
        release = asyncio.Event()
        order: list[str] = []

        async def execute(effect: Effect) -> None:
            order.append(effect.kind + ":start")
            if effect.kind == "mail.create_folder":
                started.set()
                await release.wait()
            order.append(effect.kind + ":end")

        runner = EffectRunner(execute, lambda _event: None)
        runner.start(Effect("mail.create_folder"))
        await started.wait()
        runner.start(Effect("system.disconnect"))
        await asyncio.sleep(0.01)
        assert order == ["mail.create_folder:start"]
        release.set()
        await runner.close()
        assert order == [
            "mail.create_folder:start",
            "mail.create_folder:end",
            "system.disconnect:start",
            "system.disconnect:end",
        ]

    asyncio.run(scenario())


def test_config_push_and_pull_share_a_lane() -> None:
    from postlatch.terminal.effects import _lane

    assert _lane("config.ledger.push") == _lane("config.ledger.pull.apply") == _lane("system.reload")



def test_effect_runner_preserves_safe_exception_details() -> None:
    async def execute(_effect: Effect) -> None:
        cause = ValueError("UID response mismatch, token=hidden-token")
        raise RuntimeError("FETCH failed\r\npassword='hidden-password'\x1b[31m") from cause

    async def scenario() -> None:
        events = []
        runner = EffectRunner(execute, events.append)
        runner.start(Effect("jobs.rule-run.execute"))
        await runner.close()
        assert len(events) == 1
        event = events[0]
        assert event.error_type == "RuntimeError"
        assert event.error_message is not None
        assert "FETCH failed" in event.error_message
        assert "caused by ValueError: UID response mismatch, token=[redacted]" in event.error_message
        assert "hidden-password" not in event.error_message
        assert "hidden-token" not in event.error_message
        assert "\r" not in event.error_message
        assert "\x1b" not in event.error_message

    asyncio.run(scenario())


def test_safe_exception_message_is_bounded_and_redacts_authentication_values() -> None:
    message = safe_exception_message(RuntimeError("Authorization: Bearer bearer-secret " + "x" * 1000))

    assert len(message) == 800
    assert "bearer-secret" not in message
    assert "Authorization: [redacted]" in message
