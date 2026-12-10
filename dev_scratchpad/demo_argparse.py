import argparse

syntax_help = {
    "run": (("run", "Run the ZTP main program in shell mode begin listening for TFTP requests"),),
    "install": (("install", "Run the ZTP installer"),),
    "upgrade": (("upgrade", "Run the ZTP upgrade process to update the software"),),
    "show": (
        ("show {config|run} [raw]", "Show ZTP configuration.\n[optional] raw argument shows JSON data."),
        ("show log [tail <number>]", "Show or tail the log file")
    ),
    "show_config": (("show config [raw]", "Show ZTP configuration.\n[optional] raw argument shows JSON data."),),
    "show_run": (("show run [raw]", "Show ZTP configuration.\n[optional] raw argument shows JSON data."),)
}

def print_help(help_item):
    if help_item not in syntax_help.keys():
        print("Help for this command not available.")
        return

    print("\nSyntax:")
    helps = syntax_help[help_item]
    prefix = "    ztp "
    syntax_len_max = len(f"{prefix}{max((x[0] for x in helps), key=len)}")
    for help in helps:
        syntax_txt = f"{prefix}{help[0]}"
        syntax_len = len(syntax_txt)
        spacer = syntax_len_max - syntax_len + 4
        help_txt = help[1].replace("\n", f"\n{" " * (syntax_len + spacer)}")
        print(f"{syntax_txt}{" " * spacer}{help_txt}")
    print("")

def cli_show(arg_list):
    cmd = f"show {' '.join(arg_list).strip()}"
    match cmd:
        case "show config" | "show run":
            print("Showing configuration!")
        case _:
            if cmd[-2:] == "-h":
                help_item = (cmd.replace(" -h", "")).replace(" ", "_")
            else:
                help_item = cmd.replace(" ", "_")
            print_help(help_item)

def main():
    parser = argparse.ArgumentParser(add_help=False, exit_on_error=False)

    parser.add_argument(
        "action",
        choices=[
            "run", "install", "upgrade", "show", "set",
            "clear", "request", "service", "version"
        ]
    )
    parser.add_argument("action_params", nargs=argparse.REMAINDER)

    try:
        args = parser.parse_args()
    except argparse.ArgumentError:
        print("Full Help Text")

    match args.action:
        case "run":
            pass
        case "show":
            cli_show(args.action_params)

if __name__ == "__main__":
    main()
