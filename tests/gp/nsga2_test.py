from abc import ABC
from dataclasses import dataclass
from typing import Annotated

from geml.simplegp import SimpleGP
from geneticengine.algorithms.gp.operators.nsga2 import (
    crowding_distances,
    non_dominated_fronts,
    phenotype_key,
    select_survivors,
)
from geneticengine.evaluation.recorder import SearchRecorder
from geneticengine.grammar.grammar import extract_grammar
from geneticengine.grammar.metahandlers.ints import IntRange
from geneticengine.problems import Fitness, MultiObjectiveProblem
from geneticengine.solutions.individual import ConcreteIndividual


class Root(ABC):
    pass


@dataclass
class Leaf(Root):
    v: Annotated[int, IntRange(0, 1000)]


def evaluated(problem, a, b):
    ind = ConcreteIndividual(instance=(a, b))
    ind.set_fitness(problem, Fitness([a, b]))
    return ind


def make_problem():
    return MultiObjectiveProblem(lambda x: [0.0, 0.0], [True, True])


class TestNSGA2Parts:
    def test_fronts_are_ordered_by_dominance(self):
        problem = make_problem()
        a, b, c, d = (evaluated(problem, *x) for x in [(1, 5), (5, 1), (6, 6), (7, 7)])
        fronts = non_dominated_fronts([d, c, b, a], problem)
        assert [set(map(id, f)) for f in fronts] == [{id(a), id(b)}, {id(c)}, {id(d)}]

    def test_crowding_distance_keeps_extremes_and_prefers_isolated(self):
        problem = make_problem()
        front = [evaluated(problem, x, 10 - x) for x in (0, 1, 2, 8, 10)]
        distance = crowding_distances(front, problem)
        assert distance[0] == distance[-1] == float("inf")
        assert distance[3] > distance[1]  # the point at 8 has more room around it than the one at 1

    def test_survivors_fill_with_whole_fronts_and_then_the_least_crowded(self):
        problem = make_problem()
        front = [evaluated(problem, x, 10 - x) for x in (0, 1, 2, 8, 10)]
        worse = [evaluated(problem, 20, 20), evaluated(problem, 21, 21)]
        survivors = select_survivors(front + worse, problem, 4)
        assert len(survivors) == 4
        assert all(s in front for s in survivors)  # the dominated ones do not fit
        assert front[0] in survivors and front[-1] in survivors  # extremes are kept
        survivors = select_survivors(front + worse, problem, 6)
        assert set(map(id, survivors)) == set(map(id, front)) | {id(worse[0])}


class Counter(SearchRecorder):
    def __init__(self):
        self.seen = {}  # holds the individuals, so that ids are not reused

    def register(self, tracker, individual, problem, is_best):
        self.seen[id(individual)] = individual


class TestNSGA2Search:
    def test_mu_plus_lambda_search(self):
        mu, lam, generations = 10, 6, 5
        g = extract_grammar([Leaf], Root)
        alg = SimpleGP(
            grammar=g,
            fitness_function=lambda p: [abs(p.v - 300), abs(p.v - 700)],
            minimize=[True, True],
            population_size=mu,
            max_evaluations=mu + generations * lam,
            max_depth=5,
            mutation_probability=0.3,
            crossover_probability=0.5,
            mu_plus_lambda=lam,
            seed=1,
        )
        counter = Counter()
        alg.gp.tracker.recorders.append(counter)
        front = alg.search()
        evaluations = alg.gp.tracker.get_number_evaluations()
        assert evaluations == mu + generations * lam  # every child is new, so every child costs one evaluation
        assert len(counter.seen) >= evaluations  # also children that did not survive were recorded
        assert len({phenotype_key(i) for i in front}) == len(front)  # no duplicates in the front
        assert len(non_dominated_fronts(list(front), alg.get_problem())) == 1  # the front is mutually non-dominated
