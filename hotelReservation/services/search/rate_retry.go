package search

import (
	"context"
	"math/rand"
	"os"
	"time"

	rate "github.com/delimitrou/DeathStarBench/tree/master/hotelReservation/services/rate/proto"
	"github.com/delimitrou/DeathStarBench/tree/master/hotelReservation/services/ratepilot"
	"github.com/google/uuid"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

type ratePolicy struct {
	retry   bool
	timeout time.Duration
}

func loadRatePolicy() ratePolicy {
	timeout, _ := time.ParseDuration(os.Getenv("RATE_ATTEMPT_TIMEOUT"))
	if timeout < 0 || timeout > time.Minute {
		timeout = 0
	}
	return ratePolicy{retry: os.Getenv("RATE_MAX_RETRIES") == "1", timeout: timeout}
}

func (s *Server) getRates(ctx context.Context, req *rate.Request) (*rate.Result, error) {
	p := s.policy
	correlation := ratepilot.FromRPC(ctx)
	if !p.retry && p.timeout == 0 {
		return s.rateClient.GetRates(correlation.Forward(ctx), req)
	}
	logicalID := uuid.NewString()
	for number := 1; ; number++ {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		if deadline, ok := ctx.Deadline(); ok && !time.Now().Before(deadline) {
			return nil, context.DeadlineExceeded
		}
		attempt := ratepilot.Attempt{Correlation: correlation, LogicalID: logicalID, ID: uuid.NewString(), Number: number}
		call := attempt.Outgoing(ctx)
		var cancel context.CancelFunc
		if p.timeout > 0 {
			call, cancel = context.WithTimeout(call, p.timeout)
		}
		attempt.Event("dispatch").Msg("Search.Nearby GetRates")
		result, err := s.rateClient.GetRates(call, req)
		// gRPC can report the deadline before the context timer runs.
		deadline, bounded := call.Deadline()
		timedOut := p.timeout > 0 && bounded && !time.Now().Before(deadline)
		if cancel != nil {
			cancel()
		}
		code := status.Code(err)
		attempt.Event("return").Str("status", code.String()).Msg("Search.Nearby GetRates")
		if err == nil || !p.retry || number == 2 {
			return result, err
		}
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		if code != codes.Unavailable && !(timedOut && (code == codes.DeadlineExceeded || err == context.DeadlineExceeded)) {
			return nil, err
		}
		delay := time.Duration(10+rand.Intn(11)) * time.Millisecond
		if deadline, ok := ctx.Deadline(); ok && time.Until(deadline) <= delay {
			return nil, err
		}
		timer := time.NewTimer(delay)
		select {
		case <-ctx.Done():
			timer.Stop()
			return nil, ctx.Err()
		case <-timer.C:
		}
	}
}
