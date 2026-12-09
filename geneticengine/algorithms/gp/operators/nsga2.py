from __future__ import annotations
import logging
from typing import Iterator

from geneticengine.solutions.individual import PhenotypicIndividual
from geneticengine.algorithms.gp.structure import GeneticStep
from geneticengine.algorithms.gp.operators.crossover import GenericCrossoverStep
from geneticengine.algorithms.gp.operators.mutation import GenericMutationStep
from geneticengine.problems import Problem
from geneticengine.problems.helpers import dominates
from geneticengine.random.sources import RandomSource
from geneticengine.representations.api import Representation, RepresentationWithCrossover, RepresentationWithMutation
from geneticengine.evaluation import Evaluator

logger = logging.getLogger(__name__)


def non_dominated_fronts(population: list[PhenotypicIndividual], problem: Problem) -> list[list[PhenotypicIndividual]]:
    """Splits an evaluated population into Pareto fronts. The first front is non-dominated."""
    n = len(population)
    dominated_by_count = [0] * n
    dominates_list: list[list[int]] = [[] for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if dominates(population[i], population[j], problem):
                dominates_list[i].append(j)
                dominated_by_count[j] += 1
            elif dominates(population[j], population[i], problem):
                dominates_list[j].append(i)
                dominated_by_count[i] += 1
    current = [i for i in range(n) if dominated_by_count[i] == 0]
    fronts: list[list[PhenotypicIndividual]] = []
    while current:
        fronts.append([population[i] for i in current])
        following = []
        for i in current:
            for j in dominates_list[i]:
                dominated_by_count[j] -= 1
                if dominated_by_count[j] == 0:
                    following.append(j)
        current = following
    return fronts


def crowding_distances(front: list[PhenotypicIndividual], problem: Problem) -> list[float]:
    """Crowding distance of each individual of a front (larger is less crowded). The extremes of every
    objective get an infinite distance, so that they are always kept."""
    distance = [0.0] * len(front)
    for m in range(problem.number_of_objectives()):
        values = [ind.get_fitness(problem).fitness_components[m] for ind in front]
        order = sorted(range(len(front)), key=lambda k: values[k])
        distance[order[0]] = distance[order[-1]] = float("inf")
        span = values[order[-1]] - values[order[0]]
        if span == 0:
            continue
        for rank in range(1, len(order) - 1):
            distance[order[rank]] += (values[order[rank + 1]] - values[order[rank - 1]]) / span
    return distance


def select_survivors(
    candidates: list[PhenotypicIndividual],
    problem: Problem,
    size: int,
) -> list[PhenotypicIndividual]:
    """NSGA-II survivor selection: whole Pareto fronts, best first, while they fit; from the first front that
    does not fit completely, the least crowded individuals."""
    survivors: list[PhenotypicIndividual] = []
    for front in non_dominated_fronts(candidates, problem):
        if len(survivors) + len(front) <= size:
            survivors.extend(front)
        else:
            distance = crowding_distances(front, problem)
            order = sorted(range(len(front)), key=lambda k: -distance[k])
            survivors.extend(front[k] for k in order[: size - len(survivors)])
            break
    return survivors


def rank_and_crowding(population: list[PhenotypicIndividual], problem: Problem) -> dict[int, tuple[int, float]]:
    """(Pareto rank, crowding distance) of every individual, by id(individual). Used by the crowded tournament."""
    quality: dict[int, tuple[int, float]] = {}
    for rank, front in enumerate(non_dominated_fronts(population, problem)):
        for ind, distance in zip(front, crowding_distances(front, problem)):
            quality[id(ind)] = (rank, distance)
    return quality


def phenotype_key(individual: PhenotypicIndividual) -> str:
    """Two individuals with the same key are the same solution."""
    return str(individual.get_phenotype())


class NSGA2Step(GeneticStep):
    """NSGA-II as a (mu + lambda) step.

    1. `n_offspring` (lambda) children are created from the parents (mu = the current population). Parents are
       chosen by crowded binary tournament (lower Pareto rank wins, then larger crowding distance). A pair is
       crossed over with `crossover_probability`; a child that is not the result of a crossover is always mutated,
       and a crossover child is mutated with `mutation_probability`. Hence every child differs genotypically from
       its parents, and children whose phenotype already exists are dropped and replaced.
    2. The children are evaluated (parents already have a fitness, so only the children are sent to the evaluator).
    3. The best `target_size` of the parents and children together survive (`select_survivors`).

    With `tracker` set, the children are also registered with the tracker's recorders and Pareto archive, so
    that children that do not survive are logged too."""

    def __init__(
        self,
        n_offspring: int | None = None,
        crossover_probability: float = 0.75,
        mutation_probability: float = 0.15,
        max_attempts_per_child: int = 50,
    ):
        self.n_offspring = n_offspring
        self.crossover_probability = crossover_probability
        self.mutation_probability = mutation_probability
        self.max_attempts_per_child = max_attempts_per_child
        self.tracker = None  # ProgressTracker; set by the algorithm that owns the step

    @staticmethod
    def crowded_tournament(
        parents: list[PhenotypicIndividual],
        quality: dict[int, tuple[int, float]],
        random: RandomSource,
    ) -> PhenotypicIndividual:
        a, b = random.choice(parents), random.choice(parents)
        rank_a, distance_a = quality[id(a)]
        rank_b, distance_b = quality[id(b)]
        return a if (rank_a, -distance_a) <= (rank_b, -distance_b) else b

    def create_offspring(
        self,
        parents: list[PhenotypicIndividual],
        representation: Representation,
        random: RandomSource,
        problem: Problem,
        count: int,
        generation: int,
    ) -> list[PhenotypicIndividual]:
        assert isinstance(representation, RepresentationWithCrossover)
        assert isinstance(representation, RepresentationWithMutation)
        quality = rank_and_crowding(parents, problem)
        crossover = GenericCrossoverStep()
        mutation = GenericMutationStep()
        taken = {phenotype_key(p) for p in parents}
        offspring: list[PhenotypicIndividual] = []
        attempts = 0
        while len(offspring) < count and attempts < self.max_attempts_per_child * count:
            attempts += 1
            p1 = self.crowded_tournament(parents, quality, random)
            p2 = self.crowded_tournament(parents, quality, random)
            if random.random_float(0, 1) <= self.crossover_probability:
                children = list(crossover.crossover(random, p1, p2, representation))
                crossed = True
            else:
                children = [mutation.wrap(representation, p1.genotype), mutation.wrap(representation, p2.genotype)]
                crossed = False
            for child in children:
                if len(offspring) >= count:
                    break
                if not crossed or random.random_float(0, 1) <= self.mutation_probability:
                    child = mutation.wrap(representation, representation.mutate(random, child.genotype))
                key = phenotype_key(child)
                if key in taken:
                    continue
                taken.add(key)
                child.metadata["generation"] = generation
                offspring.append(child)
        if len(offspring) < count:
            logger.warning(f"Only {len(offspring)} of {count} distinct children could be created.")
        return offspring

    def iterate(
        self,
        problem: Problem,
        evaluator: Evaluator,
        representation: Representation,
        random: RandomSource,
        population: Iterator[PhenotypicIndividual],
        target_size: int,
        generation: int,
    ) -> Iterator[PhenotypicIndividual]:
        parents = list(evaluator.evaluate(problem, population))
        offspring = self.create_offspring(
            parents,
            representation,
            random,
            problem,
            self.n_offspring or target_size,
            generation,
        )
        parent_ids = {id(p) for p in parents}
        candidates = list(evaluator.evaluate(problem, parents + offspring))
        if self.tracker is not None:
            self.tracker.record([c for c in candidates if id(c) not in parent_ids])
        yield from select_survivors(candidates, problem, target_size)
