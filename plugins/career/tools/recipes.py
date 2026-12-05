"""The retired workspace recipe entrance directs callers to OpenCLI adapters."""
from runtime import Refused


def save(*args, **kwargs):
    raise Refused('OPENCLI_ADAPTER_REQUIRED', 'Keep site commands, readers and notes in ~/.opencli/clis/<site>/.')


if __name__ == '__main__':
    import json
    import sys
    try:
        save()
    except Refused as error:
        print(json.dumps({'ok':False,'code':error.code,'error':str(error)}),file=sys.stderr)
        sys.exit(1)
