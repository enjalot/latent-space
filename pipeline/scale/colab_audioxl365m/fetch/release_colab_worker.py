"""Release a named runtime through the CLI's authenticated API without waiting on a kernel.

Run with the Python interpreter installed beside the colab CLI. This is the
cleanup backstop for a hung websocket/kernel shutdown, not a session-state edit.
"""
import sys
from colab_cli.auth import AuthProvider
from colab_cli.client import ColabRequestError
from colab_cli.common import state
from colab_cli.utils import get_status_code


def main():
    config, name = sys.argv[1:]
    if name not in {'hex-audio-scale-1', 'hex-audio-scale-2', 'hex-audio-scale-3'}:
        raise ValueError('This cleanup helper only owns the three campaign workers')
    state.auth_provider = AuthProvider.ADC
    state.config_path = config
    session = state.store.get(name)
    if session:
        try:
            state.client.unassign(session.endpoint)
        except ColabRequestError as e:
            if get_status_code(e) != 404:
                raise
        state.store.remove(name)
    print('Released '+name, flush=True)


if __name__ == '__main__':
    main()
