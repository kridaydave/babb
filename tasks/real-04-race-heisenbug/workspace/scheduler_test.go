package scheduler

import "testing"

func TestSingleJobSmoke(t *testing.T) {
	s := New(2)
	err := s.Submit(Job{
		Key: "job-1",
		Run: func() (string, error) { return "ok", nil },
	})
	if err != nil {
		t.Fatalf("unexpected err: %v", err)
	}
	s.Shutdown()
	res := s.Results()
	if res["job-1"].Output != "ok" {
		t.Fatalf("unexpected result: %+v", res)
	}
}
