package rate

import (
	"context"
	"sync"
	"time"

	pb "github.com/delimitrou/DeathStarBench/tree/master/hotelReservation/services/rate/proto"
	"github.com/delimitrou/DeathStarBench/tree/master/hotelReservation/services/ratepilot"
	"github.com/google/uuid"
)

// A non-nil channel is the occupied slot. Closing it wakes waiters to compete again.
type executionSlot struct {
	mu        sync.Mutex
	released  chan struct{}
	firstHold time.Duration
	record    func(ratepilot.Attempt, string, string, int)
}

func logSlotEvent(a ratepilot.Attempt, id, event string, occupied int) {
	a.Event(event).Str("call_id", id).Int("occupancy", occupied).Msg("Rate.GetRates experimental slot")
}

// emit samples the actual slot under the same lock that orders its transitions.
func (s *executionSlot) emit(a ratepilot.Attempt, id, event string) {
	occupied := 0
	if s.released != nil {
		occupied = 1
	}
	s.record(a, id, event, occupied)
}

func (s *executionSlot) run(ctx context.Context, req *pb.Request, handle func(context.Context, *pb.Request) (*pb.Result, error)) (*pb.Result, error) {
	a := ratepilot.Incoming(ctx)
	id := uuid.New().String()
	s.mu.Lock()
	s.emit(a, id, "arrival")
	for {
		if err := ctx.Err(); err != nil {
			s.emit(a, id, "canceled")
			s.mu.Unlock()
			return nil, err
		}
		if s.released == nil {
			break
		}
		released := s.released
		s.mu.Unlock()
		select {
		case <-ctx.Done():
		case <-released:
		}
		s.mu.Lock()
	}
	s.released = make(chan struct{})
	s.emit(a, id, "admission")
	s.mu.Unlock()
	defer func() {
		s.mu.Lock()
		close(s.released)
		s.released = nil
		s.emit(a, id, "release")
		s.mu.Unlock()
	}()
	// Synthetic pilot only: deliberately retain admission across cancellation.
	if s.firstHold > 0 && a.Number == 1 && a.ID != "" && a.LogicalID != "" {
		time.Sleep(s.firstHold)
		if err := ctx.Err(); err != nil {
			return nil, err
		}
	}
	return handle(ctx, req)
}
