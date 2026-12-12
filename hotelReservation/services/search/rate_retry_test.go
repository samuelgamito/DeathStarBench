package search

import (
	"context"
	"testing"
	"time"

	rate "github.com/delimitrou/DeathStarBench/tree/master/hotelReservation/services/rate/proto"
	"github.com/delimitrou/DeathStarBench/tree/master/hotelReservation/services/ratepilot"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

type fakeRate func(context.Context) error

func (f fakeRate) GetRates(ctx context.Context, _ *rate.Request, _ ...grpc.CallOption) (*rate.Result, error) {
	return nil, f(ctx)
}

func TestRateAttempts(t *testing.T) {
	for _, tc := range []struct {
		name  string
		retry bool
		code  codes.Code
		want  int
	}{
		{"off", false, codes.Unavailable, 1}, {"transient", true, codes.Unavailable, 2}, {"permanent", true, codes.InvalidArgument, 1}, {"success", true, codes.OK, 1}, {"remote deadline", true, codes.DeadlineExceeded, 1}, {"cancel parent", true, codes.Unavailable, 1}, {"attempt timeout", true, codes.DeadlineExceeded, 2},
	} {
		t.Run(tc.name, func(t *testing.T) {
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			var seen []ratepilot.Attempt
			s := Server{policy: ratePolicy{retry: tc.retry, timeout: time.Second}}
			if tc.name == "attempt timeout" {
				s.policy.timeout = 5 * time.Millisecond
			}
			s.rateClient = fakeRate(func(call context.Context) error {
				md, _ := metadata.FromOutgoingContext(call)
				a := ratepilot.Incoming(metadata.NewIncomingContext(context.Background(), md))
				seen = append(seen, a)
				if a.Number != len(seen) || a.ID == "" || a.LogicalID == "" || a.LogicalID != seen[0].LogicalID || len(seen) > 1 && a.ID == seen[0].ID {
					t.Fatal(seen)
				}
				if tc.name == "cancel parent" {
					cancel()
				}
				if tc.name == "attempt timeout" {
					<-call.Done()
				}
				return status.Error(tc.code, "test")
			})
			_, err := s.getRates(ctx, &rate.Request{})
			if len(seen) != tc.want || tc.name == "cancel parent" && err != context.Canceled {
				t.Fatal(seen, err)
			}
		})
	}
}

func TestRateParentDeadline(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	defer cancel()
	parent, _ := ctx.Deadline()
	calls := 0
	s := Server{policy: ratePolicy{retry: true, timeout: 2 * time.Minute}}
	s.rateClient = fakeRate(func(call context.Context) error {
		calls++
		if deadline, _ := call.Deadline(); !deadline.Equal(parent) {
			t.Fatal(deadline)
		}
		return status.Error(codes.Unavailable, "test")
	})
	s.getRates(ctx, nil)
	if calls != 2 {
		t.Fatal(calls)
	}
}
