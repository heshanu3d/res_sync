package syncer

import (
	"github.com/heshanu3d/res_sync/internal/model"
	"path/filepath"
	"testing"
)

func TestResolveRejectsTraversal(t *testing.T) {
	i := model.Item{Type: "directory", Path: filepath.Join(t.TempDir(), "root")}
	for _, p := range []string{"../escape", "a/../../escape", "/absolute", `..\escape`, "./file"} {
		if _, err := Resolve(i, p); err == nil {
			t.Errorf("accepted unsafe path %q", p)
		}
	}
	if _, err := Resolve(i, "sub/file.txt"); err != nil {
		t.Fatal(err)
	}
}
