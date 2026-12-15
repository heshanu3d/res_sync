package syncer

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"strings"

	"github.com/heshanu3d/res_sync/internal/model"
)

type Entry struct {
	ItemID string `json:"item_id"`
	Rel    string `json:"rel"`
	Dir    bool   `json:"dir"`
	Size   int64  `json:"size"`
	Hash   string `json:"hash,omitempty"`
	Mtime  int64  `json:"mtime"`
}
type Manifest struct {
	Entries []Entry  `json:"entries"`
	Skipped []string `json:"skipped"`
}

func HashFile(ctx context.Context, path string) (string, os.FileInfo, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", nil, err
	}
	defer f.Close()
	before, err := f.Stat()
	if err != nil {
		return "", nil, err
	}
	if !before.Mode().IsRegular() {
		return "", nil, fmt.Errorf("not a regular file: %s", path)
	}
	h := sha256.New()
	buf := make([]byte, 256*1024)
	for {
		if err = ctx.Err(); err != nil {
			return "", nil, err
		}
		n, e := f.Read(buf)
		if n > 0 {
			_, _ = h.Write(buf[:n])
		}
		if e == io.EOF {
			break
		}
		if e != nil {
			return "", nil, e
		}
	}
	after, err := f.Stat()
	if err != nil {
		return "", nil, err
	}
	if before.Size() != after.Size() || !before.ModTime().Equal(after.ModTime()) {
		return "", nil, fmt.Errorf("source changed during reading: %s", path)
	}
	return hex.EncodeToString(h.Sum(nil)), after, nil
}

// Resolve accepts only slash-separated relative paths and never follows a symlink.
func Resolve(item model.Item, rel string) (string, error) {
	if strings.Contains(rel, "\\") || strings.HasPrefix(rel, "/") {
		return "", fmt.Errorf("invalid relative path %q", rel)
	}
	if item.Type == "file" && rel != "" {
		return "", fmt.Errorf("file item cannot have a child path")
	}
	for _, part := range strings.Split(rel, "/") {
		if part == ".." || part == "." {
			return "", fmt.Errorf("invalid path component")
		}
	}
	root := filepath.Clean(item.Path)
	p := filepath.Join(root, filepath.FromSlash(rel))
	check, err := filepath.Rel(root, p)
	if err != nil || check == ".." || strings.HasPrefix(check, ".."+string(os.PathSeparator)) {
		return "", fmt.Errorf("path escapes item root")
	}
	// Inspect existing components, including the item root. Never follow a symlink.
	current := root
	parts := []string{}
	if rel != "" {
		parts = strings.Split(rel, "/")
	}
	for i := -1; i < len(parts); i++ {
		if i >= 0 {
			current = filepath.Join(current, parts[i])
		}
		info, e := os.Lstat(current)
		if os.IsNotExist(e) {
			continue
		}
		if e != nil {
			return "", e
		}
		if info.Mode()&os.ModeSymlink != 0 {
			return "", fmt.Errorf("symlink is not allowed: %s", current)
		}
	}
	return p, nil
}

func Scan(ctx context.Context, items []model.Item, allowMissing bool) (Manifest, error) {
	return scan(ctx, items, allowMissing, true)
}
func ScanMetadata(ctx context.Context, items []model.Item, allowMissing bool) (Manifest, error) {
	return scan(ctx, items, allowMissing, false)
}
func scan(ctx context.Context, items []model.Item, allowMissing, hashes bool) (Manifest, error) {
	m := Manifest{Entries: []Entry{}, Skipped: []string{}}
	for _, item := range items {
		filter, err := NewFilter(item)
		if err != nil {
			return m, err
		}
		root, err := Resolve(item, "")
		if err != nil {
			return m, err
		}
		info, err := os.Lstat(root)
		if os.IsNotExist(err) && allowMissing {
			continue
		}
		if err != nil {
			return m, fmt.Errorf("%s: %w", root, err)
		}
		if (item.Type == "directory") != info.IsDir() {
			return m, fmt.Errorf("type mismatch: %s", root)
		}
		var itemEntries []Entry
		neededDirs := map[string]bool{}
		markParents := func(rel string) {
			for rel != "" {
				rel = path.Dir(rel)
				if rel == "." {
					rel = ""
				}
				neededDirs[rel] = true
			}
		}
		err = filepath.WalkDir(root, func(filePath string, ent fs.DirEntry, err error) error {
			if err != nil {
				return err
			}
			if err = ctx.Err(); err != nil {
				return err
			}
			rel, err := filepath.Rel(root, filePath)
			if err != nil {
				return err
			}
			if rel == "." {
				rel = ""
			}
			rel = filepath.ToSlash(rel)
			if filter.Blacklisted(rel) {
				if ent.IsDir() {
					return filepath.SkipDir
				}
				return nil
			}
			allowed := filter.Allowed(rel)
			if !allowed && !ent.IsDir() {
				return nil
			}
			if ent.Type()&os.ModeSymlink != 0 {
				m.Skipped = append(m.Skipped, item.ID+":"+rel)
				if ent.IsDir() {
					return filepath.SkipDir
				}
				return nil
			}
			info, err := ent.Info()
			if err != nil {
				return err
			}
			entry := Entry{ItemID: item.ID, Rel: rel, Dir: info.IsDir(), Size: info.Size(), Mtime: info.ModTime().UnixNano()}
			if !entry.Dir {
				if !info.Mode().IsRegular() {
					m.Skipped = append(m.Skipped, item.ID+":"+rel)
					return nil
				}
				if hashes {
					entry.Hash, info, err = HashFile(ctx, filePath)
					if err != nil {
						return err
					}
					entry.Size = info.Size()
					entry.Mtime = info.ModTime().UnixNano()
				}
			}
			if allowed && rel != "" {
				markParents(rel)
			}
			itemEntries = append(itemEntries, entry)
			return nil
		})
		if err != nil {
			return m, err
		}
		for _, entry := range itemEntries {
			if entry.Dir && filter.HasWhitelist() && !neededDirs[entry.Rel] && (entry.Rel == "" || !filter.Allowed(entry.Rel)) {
				continue
			}
			m.Entries = append(m.Entries, entry)
		}
	}
	return m, nil
}

type Plan struct {
	Files      []Entry `json:"files"`
	Dirs       []Entry `json:"dirs"`
	TotalBytes int64   `json:"total_bytes"`
}

func Compare(source, target Manifest) (Plan, error) {
	p := Plan{Files: []Entry{}, Dirs: []Entry{}}
	dest := map[string]Entry{}
	key := func(e Entry) string { return e.ItemID + "\x00" + e.Rel }
	for _, e := range target.Entries {
		dest[key(e)] = e
	}
	for _, e := range source.Entries {
		d, ok := dest[key(e)]
		if ok && d.Dir != e.Dir {
			return p, fmt.Errorf("file/directory conflict: %s:%s", e.ItemID, e.Rel)
		}
		if e.Dir {
			if !ok {
				p.Dirs = append(p.Dirs, e)
			}
			continue
		}
		if !ok || e.Size != d.Size || e.Hash != d.Hash {
			p.Files = append(p.Files, e)
			p.TotalBytes += e.Size
		}
	}
	return p, nil
}
