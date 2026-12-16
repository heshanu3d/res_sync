package syncer

import (
	"regexp"
	"strings"

	"github.com/heshanu3d/res_sync/internal/model"
)

// Filter matches slash-separated paths relative to an item's directory.
// A matching directory applies to all descendants. Modes are mutually exclusive.
type Filter struct {
	white []*regexp.Regexp
	black []*regexp.Regexp
}

func NewFilter(item model.Item) (Filter, error) {
	if err := model.ValidateFilterMode(item.Whitelist, item.Blacklist); err != nil {
		return Filter{}, err
	}
	white, black, err := model.CompilePatterns(item.Whitelist, item.Blacklist)
	return Filter{white: white, black: black}, err
}

func (f Filter) HasWhitelist() bool { return len(f.white) != 0 }

func matchesPathOrParent(patterns []*regexp.Regexp, rel string) bool {
	parts := strings.Split(rel, "/")
	for i := range parts {
		candidate := strings.Join(parts[:i+1], "/")
		for _, pattern := range patterns {
			if pattern.MatchString(candidate) {
				return true
			}
		}
	}
	return false
}

func (f Filter) Blacklisted(rel string) bool {
	return rel != "" && matchesPathOrParent(f.black, rel)
}

func (f Filter) Allowed(rel string) bool {
	if rel == "" {
		return true
	}
	return !f.Blacklisted(rel) && (len(f.white) == 0 || matchesPathOrParent(f.white, rel))
}
