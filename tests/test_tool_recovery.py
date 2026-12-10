from datetime import timedelta

import pytest

from app.governance.startup_recovery import recover_orphaned_tool_invocations


@pytest.mark.asyncio
async def test_startup_recovery_delegates_to_repository():
    class Repository:
        async def release_stale_processing(self, lease_timeout):
            assert lease_timeout == timedelta(minutes=2)
            return 3

    assert await recover_orphaned_tool_invocations(Repository()) == 3
