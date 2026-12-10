# pylint: disable=missing-docstring

import re

def make_table(columnorder, tabledata):    # pylint: enable=too-many-locals
    if not isinstance(tabledata, list):
        tabledata = [tabledata]

    tablewrap = "#"
    headsep = "="
    columnsep = "|"
    columnspace = "  "

    len_dict = {}
    for columnhead in columnorder:
        len_dict[columnhead] = len(columnhead)

    for row in tabledata:
        for columnhead in columnorder:
            if len(str(row[columnhead])) > len_dict[columnhead]:
                len_dict[columnhead] = len(str(row[columnhead]))

    totalwidth = sum(
        [
            sum(len_dict.values()), # sum of max col widths
            len(columnorder) * len(columnspace) * 2, # len of field spacing
            len(columnorder) - 1, # len of all separators
            2 # len of leading / trailing characters
        ]
    )

    result = f"{tablewrap*totalwidth}\n{tablewrap}"

    column_remaining = len(columnorder)
    for columnhead in columnorder:
        # Cell size with spacers
        l_cell = len_dict[columnhead] + (2 * len(columnspace))
        # Length of data in cell
        l_data = len(columnhead)
        result += "".join(
            [
                # Lead space is half of cell length minus data length
                " " * int((l_cell - l_data) / 2),
                columnhead,
                # Tail space is cell length minus consumed space
                " " * (l_cell - l_data - int((l_cell - l_data) / 2))
            ]
        )

        if column_remaining > 1:
            result += columnsep

        column_remaining -= 1

    result += f"{tablewrap}\n{tablewrap}{headsep*(totalwidth-2)}{tablewrap}\n"

    result += tablewrap
    for row in tabledata:
        column_remaining = len(columnorder)
        for columnhead in columnorder:
            # Cell size with spacers
            l_cell = len_dict[columnhead] + (2 * len(columnspace))
            # Length of data in cell
            l_data = len(str(row[columnhead]))
            # Regex from 1.5.1. Not sure if it is needed. Disabled for now.
            # l_data = len(re.sub(r'\x1b[^m]*m', "",  str(row[columnhead])))
            result += "".join(
                [
                    # Lead space is half of cell length minus data length
                    " " * int((l_cell - l_data) / 2),
                    str(row[columnhead]),
                    # Tail space is cell length minus consumed space
                    " " * (l_cell - l_data - int((l_cell - l_data) / 2))
                ]
            )

            if column_remaining == 1:
                result += tablewrap + "\n" + tablewrap
            else:
                result += columnsep

            column_remaining -= 1

    result += tablewrap * (totalwidth - 1)

    return result

col_ord = ['time', 'ipaddr', 'filename', 'filesize', 'bytessent', 'percent', 'rate', 'active']
tab_data = [
    {
        'time': '2026-11-22 08:59:29',
        'ipaddr': '192.168.1.6',
        'ports': {...},
        'filename': 'network-confg',
        'position': 512,
        'bytessent': 512,
        'active': False,
        'filesize': 72,
        'percent': 100.0,
        'rate': '0 bps'
    },
    {
        'time': '2026-11-22 08:58:37',
        'ipaddr': '192.168.1.6',
        'ports': {...},
        'filename': 'network-confg',
        'position': 512,
        'bytessent': 512,
        'active': False,
        'filesize': 72,
        'percent': 100.0,
        'rate': '0 bps'
    }
]

print(make_table (columnorder=col_ord, tabledata=tab_data))
