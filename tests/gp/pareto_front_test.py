from geneticengine.evaluation.tracker import ParetoFront
from geneticengine.problems import Fitness, MultiObjectiveProblem
from geneticengine.solutions.individual import ConcreteIndividual


def make_problem():
    return MultiObjectiveProblem(lambda x: [0.0, 0.0], [True, True])


def evaluated(problem, a, b):
    ind = ConcreteIndividual(instance=(a, b))
    ind.set_fitness(problem, Fitness([a, b]))
    return ind


class TestParetoFront:
    def test_dominated_individual_is_not_kept(self):
        problem = make_problem()
        front = ParetoFront(problem)
        good, other, bad = evaluated(problem, 1, 5), evaluated(problem, 5, 1), evaluated(problem, 6, 6)
        assert front.append(good)
        assert front.append(other)
        assert not front.append(bad)
        assert sorted(front.to_list(), key=id) == sorted([good, other], key=id)

    def test_new_individual_removes_those_it_dominates(self):
        problem = make_problem()
        front = ParetoFront(problem)
        a, b, better = evaluated(problem, 2, 5), evaluated(problem, 5, 2), evaluated(problem, 1, 1)
        front.append(a)
        front.append(b)
        assert front.append(better)
        assert front.to_list() == [better]

    def test_registering_the_same_individual_again_adds_nothing(self):
        problem = make_problem()
        front = ParetoFront(problem)
        a, b = evaluated(problem, 1, 5), evaluated(problem, 5, 1)
        for _ in range(3):
            front.append(a)
            front.append(b)
        assert len(front.to_list()) == 2

    def test_equal_fitness_is_not_added_twice(self):
        problem = make_problem()
        front = ParetoFront(problem)
        first, copy = evaluated(problem, 3, 3), evaluated(problem, 3, 3)
        assert front.append(first)
        assert not front.append(copy)
        assert front.to_list() == [first]
