# Compatible with ranger 1.6.0 through 1.7.*
#
# This plugin adds the new macro %date which is substituted with the current
# date in commands that allow macros.  You can test it with the command
# ":shell echo %date; read"

# from __future__ import (absolute_import, division, print_function)

import ranger.core.actions
from ranger.core.actions import Actions

from integ.ranger_macros import add_date_macros

# Save the original macro function
GET_MACROS_OLD = ranger.core.actions.Actions.get_macros


# Define a new macro function
def get_macros_with_date(self: Actions) -> dict[str, object]:
    return add_date_macros(GET_MACROS_OLD(self))


# Overwrite the old one
ranger.core.actions.Actions.get_macros = get_macros_with_date
