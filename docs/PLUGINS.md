# Writing a DroidWerk plugin

Plugins add brand- or chipset-specific knowledge without touching the core. Each plugin is a
folder in `plugins/` with a `plugin.py` that exposes a module-level `PLUGIN` instance.

```text
plugins/
└── mybrand/
    ├── __init__.py
    └── plugin.py      # defines PLUGIN
```

## Manufacturer plugin (recommended)

Subclass `ManufacturerPlugin` and configure it. Every method of the shared interface is already
implemented.

```python
from plugins.base.interface import PluginMetadata, UnsupportedOperation
from plugins.base.manufacturer import ManufacturerPlugin


class MyBrandPlugin(ManufacturerPlugin):
    metadata = PluginMetadata(
        name="mybrand",              # must equal the folder name
        version="1.0.0",             # semantic version
        kind="manufacturer",
        manufacturer="MyBrand",
        description="MyBrand devices",
    )
    brands = ("mybrand",)            # matched against ro.product.manufacturer / brand
    usb_vendor_ids = ("1234",)       # detection hint only
    guide_key = "generic"            # key in app/recovery/official_recovery.GUIDES
    operations = ("reboot:system", "reboot:recovery")
    unsupported = (
        UnsupportedOperation(
            "Firmware flashing",
            "Why it is unsupported.",
            "Which official documentation would be required.",
            "The legitimate alternative.",
        ),
    )


PLUGIN = MyBrandPlugin()
```

Available operation keys are listed in `plugins/base/manufacturer.py::OPERATION_FACTORIES`.
Offer an operation only when it works on the brand. For example, Samsung omits
`reboot:bootloader` because Samsung devices have no fastboot.

## Chipset engine

Subclass `ChipsetPlugin` and set `soc_names`, `platform_pattern`, `usb_vendor_ids`,
`service_modes` and `unsupported`. Chipset engines identify platforms and explain service
modes. They provide **no low-level operations**.

## Rules

- **Never claim untested support.** `get_supported_devices()` must return `tested_models: []`
  until a model has been tested on real hardware.
- **Never execute directly.** `execute_supported_operation` must go through
  `OperationManager` (the base class does this), so the 10-step workflow always applies.
- **Explain every refusal.** Each `UnsupportedOperation` states the reason, the documentation
  that would be required and the legitimate alternative.
- **Return, don't raise.** Return `PluginResult` objects. The manager isolates exceptions
  anyway, but a raising plugin is reported as an error.
- No FRP, account or screen-lock removal, credential extraction or IMEI changes
  (see [SAFETY.md](SAFETY.md)).

## Testing

The contract checks in `tests/plugin_contract.py` run against every bundled plugin:

```python
from tests.plugin_contract import assert_plugin_contract
from plugins.mybrand.plugin import PLUGIN

def test_mybrand_contract():
    assert_plugin_contract(PLUGIN)
```

Add detection cases to `tests/test_plugins.py::test_detection`, then run
`.venv\Scripts\python -m pytest tests/test_plugins.py`.

## Loading and isolation

`app/core/plugin_manager.py` loads each plugin from its file path. Import errors, invalid
metadata (name, semantic version, API version, kind), exceptions or failures in
`initialize()` are recorded with a status such as `error: import failed (SyntaxError …)`, and
the remaining plugins still load. Enabled/disabled flags, versions and statuses are stored in
the SQLite `plugins` table and shown on the **Plugin Manager** page.
