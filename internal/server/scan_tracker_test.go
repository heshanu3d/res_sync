package server

import (
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/heshanu3d/res_sync/internal/config"
	"github.com/heshanu3d/res_sync/internal/model"
)

func TestScanTrackerMetadataFiltersAndUploadAcknowledgement(t *testing.T) {
	base := t.TempDir()
	root := filepath.Join(base, "source")
	if err := os.Mkdir(root, 0700); err != nil {
		t.Fatal(err)
	}
	write := func(name, value string) {
		t.Helper()
		if err := os.WriteFile(filepath.Join(root, name), []byte(value), 0600); err != nil {
			t.Fatal(err)
		}
	}
	write("allowed.txt", "one")
	write("excluded.tmp", "a")
	path := filepath.Join(base, "domains.yaml")
	ds := model.Domains{Domains: []model.Domain{{ID: "d", Name: "test", Enabled: true, Direction: "both", Items: []model.Item{{ID: "i", Name: "item", Type: "directory", Path: root, Blacklist: []string{`\.tmp$`}}}}}}
	if err := config.Write(path, ds); err != nil {
		t.Fatal(err)
	}
	tracker := newScanTracker(config.Server{DomainsFile: path})
	tracker.scan("d")
	first := tracker.state("d")
	if first.Status != "ready" || first.Revision == "" || first.UpdatedAt == "" || first.ScannedAt == "" {
		t.Fatalf("initial scan: %+v", first)
	}
	write("excluded.tmp", "changed and longer")
	tracker.scan("d")
	second := tracker.state("d")
	if first.Revision != second.Revision || first.UpdatedAt != second.UpdatedAt {
		t.Fatal("excluded change affected revision")
	}
	write("allowed.txt", "changed")
	tracker.scan("d")
	third := tracker.state("d")
	if third.Revision == second.Revision {
		t.Fatal("included change not detected")
	}
	token := "1234567890abcdef1234567890abcdef"
	if err := tracker.enqueue("d", token); err != nil {
		t.Fatal(err)
	}
	tracker.scan("d")
	ack := tracker.state("d")
	if ack.UploadToken != token || ack.PendingToken != "" {
		t.Fatalf("upload not acknowledged: %+v", ack)
	}
	if err := os.RemoveAll(root); err != nil {
		t.Fatal(err)
	}
	tracker.scan("d")
	failed := tracker.state("d")
	if failed.Status != "error" || failed.Revision != ack.Revision {
		t.Fatalf("scan error discarded revision: %+v", failed)
	}
	restored := newScanTracker(config.Server{DomainsFile: path}).state("d")
	if restored.Revision != ack.Revision || restored.UploadToken != token {
		t.Fatalf("state was not persisted: %+v", restored)
	}
	if tracker.interval() != 30*time.Minute {
		t.Fatal("default interval must be 30 minutes")
	}
}

func TestScanScheduleConfigChangesAndManualDuringScan(t *testing.T) {
	base := t.TempDir()
	path := filepath.Join(base, "domains.yaml")
	ds := model.Domains{Domains: []model.Domain{{ID: "d", Name: "old", Enabled: true, Direction: "both", Items: []model.Item{{ID: "i", Name: "item", Type: "directory", Path: base}}}}}
	if err := config.Write(path, ds); err != nil {
		t.Fatal(err)
	}
	tracker := newScanTracker(config.Server{DomainsFile: path})
	tracker.scan("d")
	ds.Domains[0].Name = "new"
	ds.Domains[0].GroupID = "group"
	if err := config.Write(path, ds); err != nil {
		t.Fatal(err)
	}
	tracker.schedule(false)
	if len(tracker.queue) != 0 {
		t.Fatal("rename or grouping should not schedule a scan")
	}
	ds.Domains[0].Items[0].Blacklist = []string{"excluded"}
	if err := config.Write(path, ds); err != nil {
		t.Fatal(err)
	}
	tracker.schedule(false)
	if len(tracker.queue) != 1 {
		t.Fatal("filter change should schedule a scan")
	}
	<-tracker.queue
	tracker.mu.Lock()
	delete(tracker.queued, "d")
	state := tracker.states["d"]
	state.Status = "scanning"
	tracker.states["d"] = state
	tracker.mu.Unlock()
	tracker.schedule(true)
	if len(tracker.queue) != 1 {
		t.Fatal("manual request during scan must schedule a follow-up")
	}
}
