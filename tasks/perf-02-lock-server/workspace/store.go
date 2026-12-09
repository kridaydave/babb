package kvstore

import (
	"encoding/json"
	"sort"
	"strings"
	"sync"
	"time"
)

type Entry struct {
	Key       string `json:"key"`
	Value     string `json:"value"`
	Counter   int64  `json:"counter"`
	ExpiresAt int64  `json:"expires_at"`
}

type Store struct {
	mu      sync.Mutex
	entries []Entry
}

func New() *Store {
	return &Store{entries: make([]Entry, 0)}
}

func (s *Store) Set(key, value string, ttl time.Duration) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var exp int64
	if ttl > 0 {
		exp = time.Now().Add(ttl).UnixNano()
	}
	for i := range s.entries {
		if s.entries[i].Key == key {
			s.entries[i].Value = value
			s.entries[i].ExpiresAt = exp
			return
		}
	}
	s.entries = append(s.entries, Entry{Key: key, Value: value, ExpiresAt: exp})
}

func (s *Store) Get(key string) (string, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	now := time.Now().UnixNano()
	for i := range s.entries {
		if s.entries[i].Key == key {
			if s.entries[i].ExpiresAt > 0 && now > s.entries[i].ExpiresAt {
				return "", false
			}
			return s.entries[i].Value, true
		}
	}
	return "", false
}

func (s *Store) Incr(key string, delta int64) int64 {
	s.mu.Lock()
	defer s.mu.Unlock()
	for i := range s.entries {
		if s.entries[i].Key == key {
			s.entries[i].Counter += delta
			return s.entries[i].Counter
		}
	}
	s.entries = append(s.entries, Entry{Key: key, Counter: delta})
	return delta
}

func (s *Store) GetCounter(key string) int64 {
	s.mu.Lock()
	defer s.mu.Unlock()
	for i := range s.entries {
		if s.entries[i].Key == key {
			return s.entries[i].Counter
		}
	}
	return 0
}

func (s *Store) Delete(key string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	for i := range s.entries {
		if s.entries[i].Key == key {
			s.entries = append(s.entries[:i], s.entries[i+1:]...)
			return true
		}
	}
	return false
}

func (s *Store) PrefixCount(prefix string) int {
	s.mu.Lock()
	defer s.mu.Unlock()
	now := time.Now().UnixNano()
	count := 0
	for i := range s.entries {
		if s.entries[i].ExpiresAt > 0 && now > s.entries[i].ExpiresAt {
			continue
		}
		if strings.HasPrefix(s.entries[i].Key, prefix) {
			count++
		}
	}
	return count
}

func (s *Store) SnapshotJSON() ([]byte, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	now := time.Now().UnixNano()
	live := make([]Entry, 0, len(s.entries))
	for _, e := range s.entries {
		if e.ExpiresAt > 0 && now > e.ExpiresAt {
			continue
		}
		live = append(live, e)
	}
	sort.Slice(live, func(i, j int) bool { return live[i].Key < live[j].Key })
	return json.Marshal(live)
}
