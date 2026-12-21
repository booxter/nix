//go:build linux

package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"strconv"

	"github.com/booxter/nix-config/btrfs-maintenance/internal/btrfsmaint"
)

func runEnsureSubvolume(ctx context.Context, arguments []string, stderr io.Writer) error {
	flags := flag.NewFlagSet("btrfs-maintenance ensure-subvolume", flag.ContinueOnError)
	flags.SetOutput(stderr)
	btrfsExecutable := flags.String("btrfs", "", "path to the btrfs executable")
	path := flags.String("path", "", "subvolume path")
	modeText := flags.String("mode", "0750", "subvolume mode in octal")
	if err := flags.Parse(arguments); err != nil {
		return err
	}
	if *btrfsExecutable == "" || *path == "" || flags.NArg() != 0 {
		flags.Usage()
		return fmt.Errorf("expected --btrfs, --path, and no positional arguments")
	}
	mode, err := strconv.ParseUint(*modeText, 8, 32)
	if err != nil || mode > 0o7777 {
		return fmt.Errorf("invalid octal mode %q", *modeText)
	}
	client := btrfsmaint.CLI{Executable: *btrfsExecutable, Stdout: os.Stdout, Stderr: os.Stderr}
	return btrfsmaint.EnsureSubvolume(ctx, client, *path, os.FileMode(mode))
}

func runScrubCommand(ctx context.Context, name string, arguments []string, stderr io.Writer) error {
	flags := flag.NewFlagSet("btrfs-maintenance "+name, flag.ContinueOnError)
	flags.SetOutput(stderr)
	btrfsExecutable := flags.String("btrfs", "", "path to the btrfs executable")
	mount := flags.String("mount", "", "Btrfs mount point")
	if err := flags.Parse(arguments); err != nil {
		return err
	}
	if *btrfsExecutable == "" || *mount == "" || flags.NArg() != 0 {
		flags.Usage()
		return fmt.Errorf("expected --btrfs, --mount, and no positional arguments")
	}
	client := btrfsmaint.CLI{
		Executable: *btrfsExecutable,
		Stdout:     os.Stdout,
		Stderr:     os.Stderr,
		ScrubLimit: os.Getenv("BTRFS_SCRUB_LIMIT"),
	}

	switch name {
	case "scrub-start-or-resume":
		return btrfsmaint.StartOrResumeScrub(ctx, client, *mount)
	case "scrub-is-interrupted":
		return client.CheckInterruptedScrub(ctx, *mount)
	default:
		return fmt.Errorf("unknown scrub command %q", name)
	}
}

func run(ctx context.Context, arguments []string, stderr io.Writer) error {
	if len(arguments) == 0 {
		return fmt.Errorf("expected a maintenance command")
	}
	switch arguments[0] {
	case "ensure-subvolume":
		return runEnsureSubvolume(ctx, arguments[1:], stderr)
	case "scrub-start-or-resume", "scrub-is-interrupted":
		return runScrubCommand(ctx, arguments[0], arguments[1:], stderr)
	default:
		return fmt.Errorf("unknown maintenance command %q", arguments[0])
	}
}

func main() {
	if err := run(context.Background(), os.Args[1:], os.Stderr); err != nil {
		// ExecCondition skips the service on exit 1 and fails it on 255.
		if errors.Is(err, btrfsmaint.ErrNotInterrupted) {
			os.Exit(1)
		}
		_, _ = fmt.Fprintln(os.Stderr, err)
		if len(os.Args) > 1 && os.Args[1] == "scrub-is-interrupted" {
			os.Exit(255)
		}
		os.Exit(1)
	}
}
