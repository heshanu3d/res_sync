package activity

// Event contains no credentials or server-side absolute paths.
type Event struct {
	Time      string `json:"time,omitempty"`
	Client    string `json:"client,omitempty"`
	Address   string `json:"address,omitempty"`
	Action    string `json:"action"`
	Status    string `json:"status"`
	Domain    string `json:"domain,omitempty"`
	File      string `json:"file,omitempty"`
	Component string `json:"component,omitempty"`
	Version   string `json:"version,omitempty"`
	Message   string `json:"message,omitempty"`
	Files     int    `json:"files,omitempty"`
	Bytes     int64  `json:"bytes,omitempty"`
}
