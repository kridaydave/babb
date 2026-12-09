package kvstore

import (
	"fmt"
	"sync"
	"testing"
	"time"
)

func TestBasicSemantics(t *testing.T) {
	s := New()
	s.Set("user:1", "alice", 0)
	s.Set("user:2", "bob", 50*time.Millisecond)
	if v, ok := s.Get("user:1"); !ok || v != "alice" {
		t.Fatalf("unexpected get: %q %v", v, ok)
	}
	if n := s.Incr("hits:home", 3); n != 3 {
		t.Fatalf("expected 3, got %d", n)
	}
	if n := s.Incr("hits:home", 4); n != 7 {
		t.Fatalf("expected 7, got %d", n)
	}
	if s.PrefixCount("user:") != 2 {
		t.Fatalf("expected 2 prefix matches")
	}
	time.Sleep(70 * time.Millisecond)
	if _, ok := s.Get("user:2"); ok {
		t.Fatalf("expected user:2 to expire")
	}
	if !s.Delete("user:1") {
		t.Fatalf("expected delete true")
	}
}

func TestConcurrentIncr(t *testing.T) {
	s := New()
	var wg sync.WaitGroup
	for g := 0; g < 8; g++ {
		wg.Add(1)
		go func(id int) {
			defer wg.Done()
			for i := 0; i < 200; i++ {
				s.Incr("shared", 1)
				s.Set(fmt.Sprintf("k:%d:%d", id, i%20), "v", 0)
			}
		}(g)
	}
	wg.Wait()
	if got := s.GetCounter("shared"); got != 1600 {
		t.Fatalf("expected 1600, got %d", got)
	}
}
