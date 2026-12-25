// Package blurayview gives MKVToolNix the directory spelling it requires.
package blurayview

import (
	"fmt"
	"os"
	"path/filepath"
)

type View struct {
	Playlist        string
	StreamDirectory string
	temp            string
}

// Open runs after the worker has opened the original playlist securely.
// Keep the torrent untouched and reject ambiguous layouts rather than
// identifying one set of clips and remuxing another.
func Open(playlist string) (*View, error) {
	disc := filepath.Dir(filepath.Dir(playlist))
	view := &View{Playlist: playlist}
	for _, name := range []string{"STREAM", "stream"} {
		info, err := os.Lstat(filepath.Join(disc, name))
		if os.IsNotExist(err) {
			continue
		}
		if err != nil {
			return nil, err
		}
		if !info.IsDir() || view.StreamDirectory != "" {
			return nil, fmt.Errorf("invalid or ambiguous Blu-ray stream directory")
		}
		view.StreamDirectory = name
	}
	if view.StreamDirectory == "" {
		return nil, fmt.Errorf("missing Blu-ray stream directory")
	}
	if view.StreamDirectory == "STREAM" {
		return view, nil
	}

	temp, err := os.MkdirTemp("", "bluray-")
	if err != nil {
		return nil, err
	}
	view.temp = temp
	dir := filepath.Join(temp, "BDMV")
	if err := os.Mkdir(dir, 0o700); err != nil {
		view.Close()
		return nil, err
	}
	for _, name := range []string{"PLAYLIST", "CLIPINF", "index.bdmv", "MovieObject.bdmv", "STREAM"} {
		source := name
		if name == "STREAM" {
			source = view.StreamDirectory
		}
		if err := os.Symlink(filepath.Join(disc, source), filepath.Join(dir, name)); err != nil {
			view.Close()
			return nil, err
		}
	}
	view.Playlist = filepath.Join(dir, "PLAYLIST", filepath.Base(playlist))
	return view, nil
}

func (view *View) Close() {
	if view.temp != "" {
		_ = os.RemoveAll(view.temp)
	}
}
